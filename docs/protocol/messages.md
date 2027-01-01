# Message catalog

One row per message. Statuses and conventions are in [README.md](README.md). Sort the table by ID. Group pairs
(request → response, or push) by giving each row its counterpart. **Evidence** says where the row comes from: a
schema file name, a class in the IL2CPP output, a frame number in a capture (never the capture itself).

**IDs.** The game has no message-ID header (LD-4, [transport.md](transport.md)). A message is named by two oneof field
numbers: the module's field in `cs.Up.req` / `cs.Dn.reply`, then the action's field in that module's `Up_Union` /
`Dn_Union`. `11/12` is module `conn` (11), action `login` (12). A push is `push/n`, field `n` of the `push.Push`
body oneof. **Name** is the module and the action's field name, then the payload type: payloads are often shared
(`msg.Empty`, `uint32`), so the action name is what names the message. READ IN CODE (schemas, LD-3).

**Pairs.** A response is paired with its request by action name, not by number. All 1,410 requests have a response
of the same name; 1,403 of them at the same numbers. The other 7 are in `guild_vault` (1132: `dice`, `autoBattle`,
`openTreasure`, `submitOrder`, `exitPanel`) and `therapy` (1136: `healNpc`, `makeMedicine`), whose `Dn_Union`
numbers the actions differently from `Up_Union`. The server must answer with the `Dn_Union` number (`gamelab/server/replies.py` does, from the schemas). The client
matches a reply to its request by `cliSeq`, not by number: on a `Dn` it takes the pending request for `Dn.cliSeq`
and passes the reply to that request's callback (READ IN CODE, game_base 20785-20826). A module's own push message with a `body` oneof (`push/14` `guild.Push`) has its own row plus one row per inner
action, `push/<n>/<m>` (`push/14/1` `guild.guildInfo`): 94 actions in 29 such messages. The client reads them by
field name in `DispatchNotify` (`push.guild.guildInfo` → `OnPushGuildMemberChanged`; READ IN CODE, game_base
17463-18247). `push/49` `card_game.Dn_CardGame` has a oneof named `ext`, not a list of actions, and is not expanded.

Who writes what: the rows come from `python -m tools.catalog` (WORK/protos), which also prints its counts; the
statuses and the `decoded:` markers in Evidence come from `python -m tools.capture_coverage --update`, which reads
the captures and rewrites the Totals paragraph too; the Totals paragraph alone can be recounted with
`python -m tools.catalog_doc` (`--fix-totals`). Do not edit those
three by hand. The 8 `conn` rows have hand-written evidence and are IMPLEMENTED (SRV-1,
`gamelab/server/handlers/conn.py`); the tools keep it.

**Builds.** Rows come from the shipped schemas (iOS 1.8.21; Android 1.8.22 ships the same pack, LD-8). The device runs
the hot update (patch 1463096, LD-12), whose schemas are a superset: 50 more rows (25 pairs in 7 modules, 2 of them
new modules), marked "hot update 1463096 only" in Evidence, from `python -m tools.catalog
WORK/protos-hotupdate-1463096 --base WORK/protos --note "hot update 1463096 only"` (PROTO-7). No shipped row
changed.

Patch 1479368 adds more. Of its new rows only the 2 that a capture holds are here (`1163/1`, both directions), marked "hot
update 1479368 only". They come from `python -m tools.find_descriptors WORK/igame-hotupdate-1479368/Pb/igame.pbe --out DIR` and
then `python -m tools.catalog DIR --base WORK/protos-hotupdate-1463096 --note "hot update 1479368 only"`, which prints them all.

Totals: 3,036 table rows (1,447 C→S, 1,442 S→C, 147 push), 2,754 SCHEMA, 258 DECODED,
24 IMPLEMENTED, 0 VERIFIED (recounted from the table on 2026-12-31; the rows come from the shipped and hot-update schema sets).

| ID | Name | Dir | Pair | Feature | Status | Evidence |
|---|---|---|---|---|---|---|
| `11/1` | `conn.sdkLogin` (`conn.Up_SDKLogin`) | C→S | `11/1` | login | IMPLEMENTED | `cs/conn/conn.proto` in `Pb/igame.pbe`; sent by `ed.Rpc:Send("conn", {sdkLogin = …})` (game_base 279964-279998); decoded: yes |
| `11/1` | `conn.sdkLogin` (`conn.Dn_SDKLogin`) | S→C | `11/1` | login | IMPLEMENTED | `cs/conn/conn.proto`; decoded: yes |
| `11/10` | `conn.reconnect` (`conn.Up_Reconnect`) | C→S | `11/10` | login | IMPLEMENTED | `cs/conn/conn.proto`; decoded: yes |
| `11/10` | `conn.reconnect` (`conn.Dn_Reconnect`) | S→C | `11/10` | login | IMPLEMENTED | `cs/conn/conn.proto`; decoded: yes |
| `11/11` | `conn.heartbeat` (`conn.Up_Heartbeat`) | C→S | `11/11` | session | IMPLEMENTED | `cs/conn/conn.proto`; decoded: yes |
| `11/11` | `conn.heartbeat` (`conn.Dn_Heartbeat`) | S→C | `11/11` | session | IMPLEMENTED | `cs/conn/conn.proto`; decoded: yes |
| `11/12` | `conn.login` (`conn.Up_Login`) | C→S | `11/12` | login | IMPLEMENTED | `cs/conn/conn.proto`; sent by `ed.Rpc:Send("conn", {login = …})` (game_base 280187-280213); decoded: yes |
| `11/12` | `conn.login` (`conn.Dn_Login`) | S→C | `11/12` | login | IMPLEMENTED | `cs/conn/conn.proto`; decoded: yes |
| `1000/1` | `bvb.joinArena` (`msg.Empty`) | C→S | `1000/1` | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `1000/1` | `bvb.joinArena` (`msg.Empty`) | S→C | `1000/1` | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `1000/2` | `bvb.joinCasual` (`msg.Empty`) | C→S | `1000/2` | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `1000/2` | `bvb.joinCasual` (`msg.Empty`) | S→C | `1000/2` | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `1000/3` | `bvb.bet` (`enumx.BattleSide`) | C→S | `1000/3` | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `1000/3` | `bvb.bet` (`msg.Empty`) | S→C | `1000/3` | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `1000/4` | `bvb.exit` (`msg.Empty`) | C→S | `1000/4` | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `1000/4` | `bvb.exit` (`msg.Empty`) | S→C | `1000/4` | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `1000/5` | `bvb.queryRoomRank` (`msg.Empty`) | C→S | `1000/5` | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `1000/5` | `bvb.queryRoomRank` (`bvb.BVBRankBoard`) | S→C | `1000/5` | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `1001/1` | `mail.openPanel` (`msg.Empty`) | C→S | `1001/1` | mail | DECODED | `cs/mail/mail.proto`; decoded: yes |
| `1001/1` | `mail.openPanel` (`mail.Dn_OpenPanel`) | S→C | `1001/1` | mail | DECODED | `cs/mail/mail.proto`; decoded: yes |
| `1001/2` | `mail.queryMails` (`mail.Up_QueryMails`) | C→S | `1001/2` | mail | SCHEMA | `cs/mail/mail.proto` |
| `1001/2` | `mail.queryMails` (`mail.Dn_QueryMails`) | S→C | `1001/2` | mail | SCHEMA | `cs/mail/mail.proto` |
| `1001/3` | `mail.read` (`uint32`) | C→S | `1001/3` | mail | SCHEMA | `cs/mail/mail.proto` |
| `1001/3` | `mail.read` (`msg.Empty`) | S→C | `1001/3` | mail | SCHEMA | `cs/mail/mail.proto` |
| `1001/4` | `mail.deleteOneMail` (`uint32`) | C→S | `1001/4` | mail | SCHEMA | `cs/mail/mail.proto` |
| `1001/4` | `mail.deleteOneMail` (`msg.Empty`) | S→C | `1001/4` | mail | SCHEMA | `cs/mail/mail.proto` |
| `1001/5` | `mail.deleteAllMails` (`msg.Empty`) | C→S | `1001/5` | mail | SCHEMA | `cs/mail/mail.proto` |
| `1001/5` | `mail.deleteAllMails` (`mail.Dn_OpenPanel`) | S→C | `1001/5` | mail | SCHEMA | `cs/mail/mail.proto` |
| `1001/6` | `mail.recvOneReward` (`uint32`) | C→S | `1001/6` | mail | SCHEMA | `cs/mail/mail.proto` |
| `1001/6` | `mail.recvOneReward` (`msg.Reward`) | S→C | `1001/6` | mail | SCHEMA | `cs/mail/mail.proto` |
| `1001/7` | `mail.recvAllReward` (`msg.Empty`) | C→S | `1001/7` | mail | DECODED | `cs/mail/mail.proto`; decoded: yes |
| `1001/7` | `mail.recvAllReward` (`mail.Dn_RecvAllReward`) | S→C | `1001/7` | mail | DECODED | `cs/mail/mail.proto`; decoded: yes |
| `1001/8` | `mail.setCollection` (`mail.Up_SetCollection`) | C→S | `1001/8` | mail | SCHEMA | `cs/mail/mail.proto` |
| `1001/8` | `mail.setCollection` (`msg.Empty`) | S→C | `1001/8` | mail | SCHEMA | `cs/mail/mail.proto` |
| `1001/9` | `mail.cancelCollection` (`mail.Up_CancelCollection`) | C→S | `1001/9` | mail | SCHEMA | `cs/mail/mail.proto` |
| `1001/9` | `mail.cancelCollection` (`msg.Empty`) | S→C | `1001/9` | mail | SCHEMA | `cs/mail/mail.proto` |
| `1002/1` | `cdkey.useCdkey` (`string`) | C→S | `1002/1` | cdkey | SCHEMA | `cs/cdkey/cdkey.proto` |
| `1002/1` | `cdkey.useCdkey` (`msg.Reward`) | S→C | `1002/1` | cdkey | SCHEMA | `cs/cdkey/cdkey.proto` |
| `1003/1` | `red_envelope.send` (`red_envelope.Up_Send`) | C→S | `1003/1` | red_envelope | SCHEMA | `cs/red_envelope/red_envelope.proto` |
| `1003/1` | `red_envelope.send` (`msg.Cost`) | S→C | `1003/1` | red_envelope | SCHEMA | `cs/red_envelope/red_envelope.proto` |
| `1003/2` | `red_envelope.recv` (`red_envelope.Up_Recv`) | C→S | `1003/2` | red_envelope | SCHEMA | `cs/red_envelope/red_envelope.proto` |
| `1003/2` | `red_envelope.recv` (`msg.Reward`) | S→C | `1003/2` | red_envelope | SCHEMA | `cs/red_envelope/red_envelope.proto` |
| `1004/1` | `slg_map.enter` (`slg_map.Up_Enter`) | C→S | `1004/1` | slg_map | SCHEMA | `cs/slg_map/slg_map.proto` |
| `1004/1` | `slg_map.enter` (`slg_map.Dn_SlgMap`) | S→C | `1004/1` | slg_map | SCHEMA | `cs/slg_map/slg_map.proto` |
| `1004/2` | `slg_map.move` (`slg_map.Up_Move`) | C→S | `1004/2` | slg_map | SCHEMA | `cs/slg_map/slg_map.proto` |
| `1004/2` | `slg_map.move` (`slg_map.Dn_Move`) | S→C | `1004/2` | slg_map | SCHEMA | `cs/slg_map/slg_map.proto` |
| `1004/3` | `slg_map.exit` (`uint32`) | C→S | `1004/3` | slg_map | SCHEMA | `cs/slg_map/slg_map.proto` |
| `1004/3` | `slg_map.exit` (`msg.Empty`) | S→C | `1004/3` | slg_map | SCHEMA | `cs/slg_map/slg_map.proto` |
| `1005/1` | `homestead_dark_invasion.openPanel` (`uint32`) | C→S | `1005/1` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/1` | `homestead_dark_invasion.openPanel` (`homestead_dark_invasion.Dn_OpenPanel`) | S→C | `1005/1` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/2` | `homestead_dark_invasion.autoBattle` (`homestead_dark_invasion.Up_AutoBattle`) | C→S | `1005/2` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/2` | `homestead_dark_invasion.autoBattle` (`homestead_dark_invasion.Dn_AutoBattle`) | S→C | `1005/2` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/3` | `homestead_dark_invasion.queryDarkInvasion` (`homestead_dark_invasion.Up_QueryDarkInvasion`) | C→S | `1005/3` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/3` | `homestead_dark_invasion.queryDarkInvasion` (`homestead_dark_invasion.Dn_QueryDarkInvasion`) | S→C | `1005/3` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/4` | `homestead_dark_invasion.openShield` (`msg.Empty`) | C→S | `1005/4` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/4` | `homestead_dark_invasion.openShield` (`homestead_dark_invasion.Dn_OpenShield`) | S→C | `1005/4` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/6` | `homestead_dark_invasion.recvProgressReward` (`homestead_dark_invasion.Up_RecvProgressReward`) | C→S | `1005/6` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/6` | `homestead_dark_invasion.recvProgressReward` (`msg.Reward`) | S→C | `1005/6` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/7` | `homestead_dark_invasion.endDarkInvasion` (`msg.Empty`) | C→S | `1005/7` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/7` | `homestead_dark_invasion.endDarkInvasion` (`homestead_dark_invasion.Dn_EndDarkInvasion`) | S→C | `1005/7` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/8` | `homestead_dark_invasion.requestHelp` (`msg.Empty`) | C→S | `1005/8` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/8` | `homestead_dark_invasion.requestHelp` (`homestead_dark_invasion.Dn_RequestHelp`) | S→C | `1005/8` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/9` | `homestead_dark_invasion.queryAllHelpedRecords` (`msg.Empty`) | C→S | `1005/9` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/9` | `homestead_dark_invasion.queryAllHelpedRecords` (`homestead_dark_invasion.Dn_QueryAllHelpedRecords`) | S→C | `1005/9` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/10` | `homestead_dark_invasion.queryCurHelpedRecords` (`msg.Empty`) | C→S | `1005/10` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1005/10` | `homestead_dark_invasion.queryCurHelpedRecords` (`homestead_dark_invasion.Dn_QueryCurHelpedRecords`) | S→C | `1005/10` | homestead_dark_invasion | SCHEMA | `cs/homestead_dark_invasion/homestead_dark_invasion.proto` |
| `1006/1` | `card_draw.queryRecord` (`uint32`) | C→S | `1006/1` | card_draw | SCHEMA | `cs/card_draw/card_draw.proto` |
| `1006/1` | `card_draw.queryRecord` (`card_draw.Dn_QueryRecord`) | S→C | `1006/1` | card_draw | SCHEMA | `cs/card_draw/card_draw.proto` |
| `1006/2` | `card_draw.cardDraw` (`card_draw.Up_CardDraw`) | C→S | `1006/2` | card_draw | SCHEMA | `cs/card_draw/card_draw.proto` |
| `1006/2` | `card_draw.cardDraw` (`card_draw.Dn_CardDraw`) | S→C | `1006/2` | card_draw | SCHEMA | `cs/card_draw/card_draw.proto` |
| `1006/3` | `card_draw.save` (`card_draw.Up_Save`) | C→S | `1006/3` | card_draw | SCHEMA | `cs/card_draw/card_draw.proto` |
| `1006/3` | `card_draw.save` (`msg.Empty`) | S→C | `1006/3` | card_draw | SCHEMA | `cs/card_draw/card_draw.proto` |
| `1006/4` | `card_draw.upgrade` (`uint32`) | C→S | `1006/4` | card_draw | SCHEMA | `cs/card_draw/card_draw.proto` |
| `1006/4` | `card_draw.upgrade` (`msg.HSCardDrawCardGroup`) | S→C | `1006/4` | card_draw | SCHEMA | `cs/card_draw/card_draw.proto` |
| `1006/5` | `card_draw.queryFormulaInfo` (`uint32`) | C→S | `1006/5` | card_draw | SCHEMA | `cs/card_draw/card_draw.proto` |
| `1006/5` | `card_draw.queryFormulaInfo` (`card_draw.Dn_QueryFormulaInfo`) | S→C | `1006/5` | card_draw | SCHEMA | `cs/card_draw/card_draw.proto` |
| `1007/1` | `pub.set` (`msg.PubEntry`) | C→S | `1007/1` | pub | SCHEMA | `cs/pub/pub.proto` |
| `1007/1` | `pub.set` (`msg.Empty`) | S→C | `1007/1` | pub | SCHEMA | `cs/pub/pub.proto` |
| `1008/1` | `rate.rate` (`rate.Up_Rate`) | C→S | `1008/1` | rate | SCHEMA | `cs/rate/rate.proto` |
| `1008/1` | `rate.rate` (`msg.Empty`) | S→C | `1008/1` | rate | SCHEMA | `cs/rate/rate.proto` |
| `1009/1` | `hero_up_reward.recvFreeReward` (`hero_up_reward.Up_RecvFreeReward`) | C→S | `1009/1` | hero_up_reward | SCHEMA | `cs/hero_up_reward/hero_up_reward.proto` |
| `1009/1` | `hero_up_reward.recvFreeReward` (`msg.Reward`) | S→C | `1009/1` | hero_up_reward | SCHEMA | `cs/hero_up_reward/hero_up_reward.proto` |
| `1009/2` | `hero_up_reward.buyPaidReward` (`hero_up_reward.Up_BuyPaidReward`) | C→S | `1009/2` | hero_up_reward | SCHEMA | `cs/hero_up_reward/hero_up_reward.proto` |
| `1009/2` | `hero_up_reward.buyPaidReward` (`msg.CostReward`) | S→C | `1009/2` | hero_up_reward | SCHEMA | `cs/hero_up_reward/hero_up_reward.proto` |
| `1010/1` | `wz_arena.openPanel` (`msg.Empty`) | C→S | `1010/1` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/1` | `wz_arena.openPanel` (`wz_arena.Dn_OpenPanel`) | S→C | `1010/1` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/2` | `wz_arena.refreshOppo` (`msg.Empty`) | C→S | `1010/2` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/2` | `wz_arena.refreshOppo` (`wz_arena.Dn_RefreshOppo`) | S→C | `1010/2` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/3` | `wz_arena.buyTickets` (`msg.Empty`) | C→S | `1010/3` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/3` | `wz_arena.buyTickets` (`wz_arena.Dn_BuyTickets`) | S→C | `1010/3` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/4` | `wz_arena.giveUpOppo` (`msg.Empty`) | C→S | `1010/4` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/4` | `wz_arena.giveUpOppo` (`msg.Empty`) | S→C | `1010/4` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/5` | `wz_arena.challenge` (`wz_arena.Up_Challenge`) | C→S | `1010/5` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/5` | `wz_arena.challenge` (`wz_arena.Dn_Challenge`) | S→C | `1010/5` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/6` | `wz_arena.setDefence` (`wz_arena.Up_SetDefence`) | C→S | `1010/6` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/6` | `wz_arena.setDefence` (`msg.CD`) | S→C | `1010/6` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/7` | `wz_arena.queryHis` (`msg.Empty`) | C→S | `1010/7` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/7` | `wz_arena.queryHis` (`wz_arena.Dn_QueryHis`) | S→C | `1010/7` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/8` | `wz_arena.queryOppos` (`msg.Empty`) | C→S | `1010/8` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/8` | `wz_arena.queryOppos` (`wz_arena.Dn_QueryOppo`) | S→C | `1010/8` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/9` | `wz_arena.setDailyReward` (`enumx.WzArenaDailySetting`) | C→S | `1010/9` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1010/9` | `wz_arena.setDailyReward` (`msg.WzArenaDailySetting`) | S→C | `1010/9` | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `1011/1` | `academy_cup.beginExchangeTeams` (`msg.Empty`) | C→S | `1011/1` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1011/1` | `academy_cup.beginExchangeTeams` (`msg.Empty`) | S→C | `1011/1` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1011/2` | `academy_cup.endExchangeTeams` (`academy_cup.Up_EndExchangeTeams`) | C→S | `1011/2` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1011/2` | `academy_cup.endExchangeTeams` (`msg.Empty`) | S→C | `1011/2` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1011/3` | `academy_cup.challenge` (`academy_cup.Up_Challenge`) | C→S | `1011/3` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1011/3` | `academy_cup.challenge` (`msg.Empty`) | S→C | `1011/3` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1011/4` | `academy_cup.challengeRetreat` (`academy_cup.Up_ChallengeRetreat`) | C→S | `1011/4` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1011/4` | `academy_cup.challengeRetreat` (`msg.Empty`) | S→C | `1011/4` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1011/5` | `academy_cup.pick` (`academy_cup.Up_Pick`) | C→S | `1011/5` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1011/5` | `academy_cup.pick` (`academy_cup.Dn_Pick`) | S→C | `1011/5` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1011/6` | `academy_cup.defeatRetreat` (`academy_cup.Up_DefeatRetreat`) | C→S | `1011/6` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1011/6` | `academy_cup.defeatRetreat` (`msg.Empty`) | S→C | `1011/6` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1011/10` | `academy_cup.openStatPanel` (`int64`) | C→S | `1011/10` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1011/10` | `academy_cup.openStatPanel` (`academy_cup.Dn_OpenStatPanel`) | S→C | `1011/10` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1011/11` | `academy_cup.openPanel` (`int64`) | C→S | `1011/11` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1011/11` | `academy_cup.openPanel` (`academy_cup.Dn_OpenPanel`) | S→C | `1011/11` | academy_cup | SCHEMA | `cs/academy_cup/academy_cup.proto` |
| `1012/1` | `elite_challenge.startBattle` (`cs_common.Up_StartBattle`) | C→S | `1012/1` | elite_challenge | SCHEMA | `cs/elite_challenge/elite_challenge.proto` |
| `1012/1` | `elite_challenge.startBattle` (`cs_common.Dn_StartBattle`) | S→C | `1012/1` | elite_challenge | SCHEMA | `cs/elite_challenge/elite_challenge.proto` |
| `1012/2` | `elite_challenge.endBattle` (`cs_common.Up_EndBattle`) | C→S | `1012/2` | elite_challenge | SCHEMA | `cs/elite_challenge/elite_challenge.proto` |
| `1012/2` | `elite_challenge.endBattle` (`cs_common.Dn_EndBattle`) | S→C | `1012/2` | elite_challenge | SCHEMA | `cs/elite_challenge/elite_challenge.proto` |
| `1013/1` | `maze.openPanel` (`msg.Empty`) | C→S | `1013/1` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/1` | `maze.openPanel` (`maze.Dn_Maze`) | S→C | `1013/1` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/2` | `maze.setHeroes` (`maze.Up_SetHeroes`) | C→S | `1013/2` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/2` | `maze.setHeroes` (`msg.Empty`) | S→C | `1013/2` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/3` | `maze.startMaze` (`uint32`) | C→S | `1013/3` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/3` | `maze.startMaze` (`maze.Dn_Maze`) | S→C | `1013/3` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/4` | `maze.endMaze` (`msg.Empty`) | C→S | `1013/4` | maze | SCHEMA | `cs/maze/maze.proto` |
| `1013/4` | `maze.endMaze` (`maze.Dn_EndMaze`) | S→C | `1013/4` | maze | SCHEMA | `cs/maze/maze.proto` |
| `1013/5` | `maze.startBattle` (`cs_common.Up_StartBattle`) | C→S | `1013/5` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/5` | `maze.startBattle` (`cs_common.Dn_StartBattle`) | S→C | `1013/5` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/6` | `maze.endBattle` (`cs_common.Up_EndBattle`) | C→S | `1013/6` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/6` | `maze.endBattle` (`maze.Dn_EndBattle`) | S→C | `1013/6` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/7` | `maze.preLeaveRoom` (`msg.Empty`) | C→S | `1013/7` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/7` | `maze.preLeaveRoom` (`maze.Dn_PreLeaveRoom`) | S→C | `1013/7` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/8` | `maze.enterNextRoom` (`uint32`) | C→S | `1013/8` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/8` | `maze.enterNextRoom` (`maze.Dn_EnterNextRoom`) | S→C | `1013/8` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/9` | `maze.chooseOne` (`maze.Up_ChooseOne`) | C→S | `1013/9` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/9` | `maze.chooseOne` (`maze.Dn_ChooseOne`) | S→C | `1013/9` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/10` | `maze.useRelic` (`maze.Up_UseRelic`) | C→S | `1013/10` | maze | SCHEMA | `cs/maze/maze.proto` |
| `1013/10` | `maze.useRelic` (`maze.Dn_UseRelic`) | S→C | `1013/10` | maze | SCHEMA | `cs/maze/maze.proto` |
| `1013/11` | `maze.buyGoods` (`uint32`) | C→S | `1013/11` | maze | SCHEMA | `cs/maze/maze.proto` |
| `1013/11` | `maze.buyGoods` (`maze.Dn_Trade`) | S→C | `1013/11` | maze | SCHEMA | `cs/maze/maze.proto` |
| `1013/12` | `maze.reqSuit` (`maze.Up_ReqSuit`) | C→S | `1013/12` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/12` | `maze.reqSuit` (`maze.Dn_ReqSuit`) | S→C | `1013/12` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/13` | `maze.refreshSuit` (`msg.Empty`) | C→S | `1013/13` | maze | SCHEMA | `cs/maze/maze.proto` |
| `1013/13` | `maze.refreshSuit` (`maze.Dn_RefreshSuit`) | S→C | `1013/13` | maze | SCHEMA | `cs/maze/maze.proto` |
| `1013/14` | `maze.rebirthPotion` (`maze.Up_RebirthPotion`) | C→S | `1013/14` | maze | SCHEMA | `cs/maze/maze.proto` |
| `1013/14` | `maze.rebirthPotion` (`maze.Dn_RebirthPotion`) | S→C | `1013/14` | maze | SCHEMA | `cs/maze/maze.proto` |
| `1013/15` | `maze.suitReplace` (`uint32`) | C→S | `1013/15` | maze | SCHEMA | `cs/maze/maze.proto` |
| `1013/15` | `maze.suitReplace` (`maze.Dn_SuitReplace`) | S→C | `1013/15` | maze | SCHEMA | `cs/maze/maze.proto` |
| `1013/16` | `maze.recvPointReward` (`maze.Up_RecvPointReward`) | C→S | `1013/16` | maze | SCHEMA | `cs/maze/maze.proto` |
| `1013/16` | `maze.recvPointReward` (`msg.Reward`) | S→C | `1013/16` | maze | SCHEMA | `cs/maze/maze.proto` |
| `1013/17` | `maze.confirmBattle` (`msg.Empty`) | C→S | `1013/17` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1013/17` | `maze.confirmBattle` (`maze.Dn_ConfirmBattle`) | S→C | `1013/17` | maze | DECODED | `cs/maze/maze.proto`; decoded: yes |
| `1014/1` | `guild.enterHall` (`guild.Up_EnterHall`) | C→S | `1014/1` | guild | DECODED | `cs/guild/guild.proto`; decoded: yes |
| `1014/1` | `guild.enterHall` (`guild.Dn_Enter`) | S→C | `1014/1` | guild | DECODED | `cs/guild/guild.proto`; decoded: yes |
| `1014/2` | `guild.exitHall` (`msg.LocX`) | C→S | `1014/2` | guild | DECODED | `cs/guild/guild.proto`; decoded: yes |
| `1014/2` | `guild.exitHall` (`msg.Empty`) | S→C | `1014/2` | guild | DECODED | `cs/guild/guild.proto`; decoded: yes |
| `1014/3` | `guild.recommend` (`msg.Empty`) | C→S | `1014/3` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/3` | `guild.recommend` (`guild.Dn_GuildList`) | S→C | `1014/3` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/4` | `guild.search` (`string`) | C→S | `1014/4` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/4` | `guild.search` (`guild.Dn_GuildList`) | S→C | `1014/4` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/5` | `guild.filter` (`guild.Up_Filter`) | C→S | `1014/5` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/5` | `guild.filter` (`guild.Dn_Filter`) | S→C | `1014/5` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/6` | `guild.openMemberList` (`int64`) | C→S | `1014/6` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/6` | `guild.openMemberList` (`guild.Dn_OpenMemberList`) | S→C | `1014/6` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/7` | `guild.create` (`guild.Up_Create`) | C→S | `1014/7` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/7` | `guild.create` (`guild.Dn_Create`) | S→C | `1014/7` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/8` | `guild.apply` (`int64`) | C→S | `1014/8` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/8` | `guild.apply` (`guild.Dn_Apply`) | S→C | `1014/8` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/9` | `guild.exit` (`msg.Empty`) | C→S | `1014/9` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/9` | `guild.exit` (`msg.Empty`) | S→C | `1014/9` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/10` | `guild.queryGuildSummaries` (`guild.Up_QueryGuildSummaries`) | C→S | `1014/10` | guild | DECODED | `cs/guild/guild.proto`; decoded: yes |
| `1014/10` | `guild.queryGuildSummaries` (`guild.Dn_QueryGuildSummaries`) | S→C | `1014/10` | guild | DECODED | `cs/guild/guild.proto`; decoded: yes |
| `1014/11` | `guild.openApplyList` (`msg.Empty`) | C→S | `1014/11` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/11` | `guild.openApplyList` (`guild.Dn_OpenApplyList`) | S→C | `1014/11` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/12` | `guild.approveApply` (`int64`) | C→S | `1014/12` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/12` | `guild.approveApply` (`uint32`) | S→C | `1014/12` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/13` | `guild.rejectApply` (`int64`) | C→S | `1014/13` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/13` | `guild.rejectApply` (`msg.Empty`) | S→C | `1014/13` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/14` | `guild.rejectAllApplies` (`msg.Empty`) | C→S | `1014/14` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/14` | `guild.rejectAllApplies` (`msg.Empty`) | S→C | `1014/14` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/15` | `guild.kickMember` (`int64`) | C→S | `1014/15` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/15` | `guild.kickMember` (`msg.Empty`) | S→C | `1014/15` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/16` | `guild.changeMemberPos` (`guild.Up_ChangePos`) | C→S | `1014/16` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/16` | `guild.changeMemberPos` (`msg.Empty`) | S→C | `1014/16` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/17` | `guild.changePresident` (`int64`) | C→S | `1014/17` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/17` | `guild.changePresident` (`msg.Empty`) | S→C | `1014/17` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/18` | `guild.changePosTitle` (`guild.Up_ChangePosTitle`) | C→S | `1014/18` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/18` | `guild.changePosTitle` (`msg.Empty`) | S→C | `1014/18` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/19` | `guild.changeName` (`string`) | C→S | `1014/19` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/19` | `guild.changeName` (`msg.Cost`) | S→C | `1014/19` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/20` | `guild.changePicture` (`guild.Up_ChangePicture`) | C→S | `1014/20` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/20` | `guild.changePicture` (`msg.Empty`) | S→C | `1014/20` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/21` | `guild.changeLabel` (`guild.Up_ChangeLabel`) | C→S | `1014/21` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/21` | `guild.changeLabel` (`msg.Empty`) | S→C | `1014/21` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/22` | `guild.changeAnnounce` (`string`) | C→S | `1014/22` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/22` | `guild.changeAnnounce` (`msg.Empty`) | S→C | `1014/22` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/23` | `guild.changeJoin` (`enumx.GuildJoin`) | C→S | `1014/23` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/23` | `guild.changeJoin` (`msg.Empty`) | S→C | `1014/23` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/24` | `guild.sendMail` (`guild.Up_SendMail`) | C→S | `1014/24` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/24` | `guild.sendMail` (`msg.CD`) | S→C | `1014/24` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/25` | `guild.changeSculpture` (`guild.Up_ChangeSculpture`) | C→S | `1014/25` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/25` | `guild.changeSculpture` (`msg.Empty`) | S→C | `1014/25` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/26` | `guild.setMinApplyGs` (`uint64`) | C→S | `1014/26` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/26` | `guild.setMinApplyGs` (`msg.Empty`) | S→C | `1014/26` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/27` | `guild.openChallengePanel` (`msg.Empty`) | C→S | `1014/27` | guild | DECODED | `cs/guild/guild.proto`; decoded: yes |
| `1014/27` | `guild.openChallengePanel` (`guild.Dn_OpenChallengePanel`) | S→C | `1014/27` | guild | DECODED | `cs/guild/guild.proto`; decoded: yes |
| `1014/28` | `guild.recvChallengeReward` (`uint32`) | C→S | `1014/28` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/28` | `guild.recvChallengeReward` (`msg.Reward`) | S→C | `1014/28` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/29` | `guild.enterBox` (`msg.Empty`) | C→S | `1014/29` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/29` | `guild.enterBox` (`guild.Dn_EnterBox`) | S→C | `1014/29` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/30` | `guild.modifyBoxRule` (`guild.Up_ModifyBoxRule`) | C→S | `1014/30` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/30` | `guild.modifyBoxRule` (`int64`) | S→C | `1014/30` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/31` | `guild.viewAutoBox` (`guild.Up_ViewAutoBox`) | C→S | `1014/31` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/31` | `guild.viewAutoBox` (`guild.Dn_ViewAutoBox`) | S→C | `1014/31` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/32` | `guild.assignExtraBox` (`guild.Up_AssignExtraBox`) | C→S | `1014/32` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/32` | `guild.assignExtraBox` (`msg.Empty`) | S→C | `1014/32` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/33` | `guild.recvBoxReward` (`uint32`) | C→S | `1014/33` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/33` | `guild.recvBoxReward` (`guild.Dn_RecvBoxReward`) | S→C | `1014/33` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/34` | `guild.changeSculptureDisplayName` (`bool`) | C→S | `1014/34` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/34` | `guild.changeSculptureDisplayName` (`msg.Empty`) | S→C | `1014/34` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/35` | `guild.openMergePanel` (`msg.Empty`) | C→S | `1014/35` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/35` | `guild.openMergePanel` (`guild.Dn_MergePanel`) | S→C | `1014/35` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/36` | `guild.refreshMergeRecommend` (`msg.Empty`) | C→S | `1014/36` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/36` | `guild.refreshMergeRecommend` (`guild.Dn_MergeRecommend`) | S→C | `1014/36` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/37` | `guild.inviteMerge` (`guild.Up_InviteMerge`) | C→S | `1014/37` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/37` | `guild.inviteMerge` (`guild.Dn_InviteMerge`) | S→C | `1014/37` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/38` | `guild.acceptMergeInvite` (`int64`) | C→S | `1014/38` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/38` | `guild.acceptMergeInvite` (`msg.Empty`) | S→C | `1014/38` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/39` | `guild.submitMergeRoster` (`guild.Up_SubmitMergeRoster`) | C→S | `1014/39` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/39` | `guild.submitMergeRoster` (`msg.Empty`) | S→C | `1014/39` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/40` | `guild.reviewMergeRoster` (`guild.Up_ReviewMergeRoster`) | C→S | `1014/40` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/40` | `guild.reviewMergeRoster` (`msg.Empty`) | S→C | `1014/40` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/41` | `guild.createGroup` (`guild.Up_CreateGroup`) | C→S | `1014/41` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/41` | `guild.createGroup` (`msg.GuildGroup`) | S→C | `1014/41` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/42` | `guild.deleteGroup` (`uint32`) | C→S | `1014/42` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/42` | `guild.deleteGroup` (`msg.Empty`) | S→C | `1014/42` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/43` | `guild.renameGroup` (`guild.Up_RenameGroup`) | C→S | `1014/43` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/43` | `guild.renameGroup` (`msg.Empty`) | S→C | `1014/43` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/44` | `guild.changeGroupLeader` (`guild.Up_ChangeGroupLeader`) | C→S | `1014/44` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/44` | `guild.changeGroupLeader` (`msg.Empty`) | S→C | `1014/44` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/45` | `guild.addGroupMembers` (`guild.Up_AddGroupMembers`) | C→S | `1014/45` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/45` | `guild.addGroupMembers` (`msg.Empty`) | S→C | `1014/45` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/46` | `guild.removeGroupMembers` (`guild.Up_RemoveGroupMembers`) | C→S | `1014/46` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/46` | `guild.removeGroupMembers` (`msg.Empty`) | S→C | `1014/46` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/47` | `guild.rejectMergeInvite` (`guild.Up_RejectMergeInvite`) | C→S | `1014/47` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/47` | `guild.rejectMergeInvite` (`msg.Empty`) | S→C | `1014/47` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/48` | `guild.cancelMerge` (`msg.Empty`) | C→S | `1014/48` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1014/48` | `guild.cancelMerge` (`msg.Empty`) | S→C | `1014/48` | guild | SCHEMA | `cs/guild/guild.proto` |
| `1015/1` | `crisis_incident.openPanel` (`msg.Empty`) | C→S | `1015/1` | crisis_incident | DECODED | `cs/crisis_incident/crisis_incident.proto`; decoded: yes |
| `1015/1` | `crisis_incident.openPanel` (`crisis_incident.Dn_OpenPanel`) | S→C | `1015/1` | crisis_incident | DECODED | `cs/crisis_incident/crisis_incident.proto`; decoded: yes |
| `1015/2` | `crisis_incident.enterRange` (`uint32`) | C→S | `1015/2` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/2` | `crisis_incident.enterRange` (`crisis_incident.Dn_EnterRange`) | S→C | `1015/2` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/3` | `crisis_incident.exitRange` (`uint32`) | C→S | `1015/3` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/3` | `crisis_incident.exitRange` (`msg.Empty`) | S→C | `1015/3` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/4` | `crisis_incident.autoBattle` (`cs_common.Up_AutoBattle`) | C→S | `1015/4` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/4` | `crisis_incident.autoBattle` (`crisis_incident.Dn_AutoBattle`) | S→C | `1015/4` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/5` | `crisis_incident.autoShareBattle` (`cs_common.Up_AutoBattle`) | C→S | `1015/5` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/5` | `crisis_incident.autoShareBattle` (`crisis_incident.Dn_AutoBattle`) | S→C | `1015/5` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/6` | `crisis_incident.autoTeamBattle` (`uint32`) | C→S | `1015/6` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/6` | `crisis_incident.autoTeamBattle` (`msg.Empty`) | S→C | `1015/6` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/7` | `crisis_incident.match` (`uint32`) | C→S | `1015/7` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/7` | `crisis_incident.match` (`msg.Empty`) | S→C | `1015/7` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/8` | `crisis_incident.leaveMatch` (`uint32`) | C→S | `1015/8` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/8` | `crisis_incident.leaveMatch` (`msg.Empty`) | S→C | `1015/8` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/9` | `crisis_incident.quickMatch` (`crisis_incident.Up_QuickMatch`) | C→S | `1015/9` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/9` | `crisis_incident.quickMatch` (`msg.Empty`) | S→C | `1015/9` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/10` | `crisis_incident.refreshEntities` (`uint32`) | C→S | `1015/10` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/10` | `crisis_incident.refreshEntities` (`crisis_incident.Dn_UCrisisIncident`) | S→C | `1015/10` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/11` | `crisis_incident.finishEntities` (`crisis_incident.Up_FinishEntities`) | C→S | `1015/11` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/11` | `crisis_incident.finishEntities` (`msg.Empty`) | S→C | `1015/11` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/13` | `crisis_incident.ritualStartCasting` (`uint32`) | C→S | `1015/13` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/13` | `crisis_incident.ritualStartCasting` (`msg.Empty`) | S→C | `1015/13` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/14` | `crisis_incident.ritualCancelCasting` (`uint32`) | C→S | `1015/14` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1015/14` | `crisis_incident.ritualCancelCasting` (`msg.Empty`) | S→C | `1015/14` | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `1016/1` | `squad.squadSet` (`squad.Up_SquadSet`) | C→S | `1016/1` | squad | SCHEMA | `cs/squad/squad.proto` |
| `1016/1` | `squad.squadSet` (`squad.Dn_SquadSet`) | S→C | `1016/1` | squad | SCHEMA | `cs/squad/squad.proto` |
| `1017/1` | `profile.setName` (`string`) | C→S | `1017/1` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/1` | `profile.setName` (`msg.Cost`) | S→C | `1017/1` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/2` | `profile.setGender` (`enumx.Gender`) | C→S | `1017/2` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/2` | `profile.setGender` (`msg.Empty`) | S→C | `1017/2` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/3` | `profile.setSignature` (`string`) | C→S | `1017/3` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/3` | `profile.setSignature` (`profile.Dn_SetSignature`) | S→C | `1017/3` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/4` | `profile.setPreference` (`profile.Up_Preference`) | C→S | `1017/4` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/4` | `profile.setPreference` (`msg.Empty`) | S→C | `1017/4` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/5` | `profile.setOneKey` (`profile.Up_SetOneKey`) | C→S | `1017/5` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/5` | `profile.setOneKey` (`msg.Cost`) | S→C | `1017/5` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/6` | `profile.setPictureAndFrame` (`profile.Up_SetPictureAndFrame`) | C→S | `1017/6` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/6` | `profile.setPictureAndFrame` (`msg.Empty`) | S→C | `1017/6` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/7` | `profile.setLang` (`enumx.Lang`) | C→S | `1017/7` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/7` | `profile.setLang` (`msg.Empty`) | S→C | `1017/7` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/8` | `profile.rmLastCustomPicture` (`msg.Empty`) | C→S | `1017/8` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/8` | `profile.rmLastCustomPicture` (`msg.Empty`) | S→C | `1017/8` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/9` | `profile.setEntiretyTitle` (`profile.Up_SetEntiretyTitle`) | C→S | `1017/9` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/9` | `profile.setEntiretyTitle` (`msg.Empty`) | S→C | `1017/9` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/10` | `profile.setCombinedTitle` (`profile.Up_SetCombinedTitle`) | C→S | `1017/10` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/10` | `profile.setCombinedTitle` (`msg.Empty`) | S→C | `1017/10` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/11` | `profile.queryRolesAndSvrIDs` (`enumx.SvrLang`) | C→S | `1017/11` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/11` | `profile.queryRolesAndSvrIDs` (`profile.Dn_RolesAndSvrIDs`) | S→C | `1017/11` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/12` | `profile.reviewCustomPicture` (`string`) | C→S | `1017/12` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/12` | `profile.reviewCustomPicture` (`msg.CD`) | S→C | `1017/12` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/13` | `profile.setShowHeroes` (`profile.Up_SetShowHeroes`) | C→S | `1017/13` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/13` | `profile.setShowHeroes` (`msg.Empty`) | S→C | `1017/13` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/14` | `profile.setHomesteadCardPicture` (`string`) | C→S | `1017/14` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1017/14` | `profile.setHomesteadCardPicture` (`msg.Empty`) | S→C | `1017/14` | profile | SCHEMA | `cs/profile/profile.proto` |
| `1018/1` | `camp_talent.activate` (`uint32`) | C→S | `1018/1` | camp_talent | SCHEMA | `cs/camp_talent/camp_talent.proto` |
| `1018/1` | `camp_talent.activate` (`camp_talent.Dn_Activate`) | S→C | `1018/1` | camp_talent | SCHEMA | `cs/camp_talent/camp_talent.proto` |
| `1018/2` | `camp_talent.levelUp` (`uint32`) | C→S | `1018/2` | camp_talent | SCHEMA | `cs/camp_talent/camp_talent.proto` |
| `1018/2` | `camp_talent.levelUp` (`camp_talent.Dn_LevelUp`) | S→C | `1018/2` | camp_talent | SCHEMA | `cs/camp_talent/camp_talent.proto` |
| `1018/3` | `camp_talent.resetAll` (`uint32`) | C→S | `1018/3` | camp_talent | SCHEMA | `cs/camp_talent/camp_talent.proto` |
| `1018/3` | `camp_talent.resetAll` (`camp_talent.Dn_ResetAll`) | S→C | `1018/3` | camp_talent | SCHEMA | `cs/camp_talent/camp_talent.proto` |
| `1018/4` | `camp_talent.swap` (`camp_talent.Up_Swap`) | C→S | `1018/4` | camp_talent | SCHEMA | `cs/camp_talent/camp_talent.proto` |
| `1018/4` | `camp_talent.swap` (`camp_talent.Dn_Swap`) | S→C | `1018/4` | camp_talent | SCHEMA | `cs/camp_talent/camp_talent.proto` |
| `1019/1` | `btrecord.queryBtRecord` (`string`) | C→S | `1019/1` | btrecord | DECODED | `cs/btrecord/btrecord.proto`; decoded: yes |
| `1019/1` | `btrecord.queryBtRecord` (`msg.BtRecord`) | S→C | `1019/1` | btrecord | DECODED | `cs/btrecord/btrecord.proto`; decoded: yes |
| `1019/2` | `btrecord.reportClientRawResult` (`btrecord.Up_ReportClientRawResult`) | C→S | `1019/2` | btrecord | SCHEMA | `cs/btrecord/btrecord.proto` |
| `1019/2` | `btrecord.reportClientRawResult` (`msg.Empty`) | S→C | `1019/2` | btrecord | SCHEMA | `cs/btrecord/btrecord.proto` |
| `1019/3` | `btrecord.recommendBtRecord` (`btrecord.Up_RecBtRecord`) | C→S | `1019/3` | btrecord | DECODED | `cs/btrecord/btrecord.proto`; decoded: yes |
| `1019/3` | `btrecord.recommendBtRecord` (`btrecord.Dn_RecBtRecord`) | S→C | `1019/3` | btrecord | DECODED | `cs/btrecord/btrecord.proto`; decoded: yes |
| `1019/4` | `btrecord.saveBtRecord` (`btrecord.Up_SaveBtRecord`) | C→S | `1019/4` | btrecord | SCHEMA | `cs/btrecord/btrecord.proto` |
| `1019/4` | `btrecord.saveBtRecord` (`msg.Empty`) | S→C | `1019/4` | btrecord | SCHEMA | `cs/btrecord/btrecord.proto` |
| `1019/5` | `btrecord.queryLineup` (`btrecord.Up_QueryLineup`) | C→S | `1019/5` | btrecord | SCHEMA | `cs/btrecord/btrecord.proto` |
| `1019/5` | `btrecord.queryLineup` (`btrecord.Dn_QueryLineup`) | S→C | `1019/5` | btrecord | SCHEMA | `cs/btrecord/btrecord.proto` |
| `1019/6` | `btrecord.queryLineups` (`btrecord.Up_QueryLineups`) | C→S | `1019/6` | btrecord | SCHEMA | `cs/btrecord/btrecord.proto` |
| `1019/6` | `btrecord.queryLineups` (`btrecord.Dn_QueryLineup`) | S→C | `1019/6` | btrecord | SCHEMA | `cs/btrecord/btrecord.proto` |
| `1020/1` | `vacuity_boss.openPanel` (`msg.Empty`) | C→S | `1020/1` | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `1020/1` | `vacuity_boss.openPanel` (`vacuity_boss.Dn_OpenPanel`) | S→C | `1020/1` | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `1020/2` | `vacuity_boss.enterRoom` (`vacuity_boss.Up_EnterRoom`) | C→S | `1020/2` | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `1020/2` | `vacuity_boss.enterRoom` (`msg.VacuityBoss`) | S→C | `1020/2` | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `1020/3` | `vacuity_boss.quitRoom` (`int64`) | C→S | `1020/3` | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `1020/3` | `vacuity_boss.quitRoom` (`msg.Empty`) | S→C | `1020/3` | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `1020/4` | `vacuity_boss.doAction` (`vacuity_boss.DoAction`) | C→S | `1020/4` | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `1020/4` | `vacuity_boss.doAction` (`vacuity_boss.Dn_Action`) | S→C | `1020/4` | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `1020/5` | `vacuity_boss.queryFinalData` (`int64`) | C→S | `1020/5` | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `1020/5` | `vacuity_boss.queryFinalData` (`vacuity_boss.FinalData`) | S→C | `1020/5` | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `1020/6` | `vacuity_boss.playerDamage` (`int64`) | C→S | `1020/6` | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `1020/6` | `vacuity_boss.playerDamage` (`bool`) | S→C | `1020/6` | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `1021/1` | `avatar.save` (`avatar.Up_Save`) | C→S | `1021/1` | avatar | SCHEMA | `cs/avatar/avatar.proto` |
| `1021/1` | `avatar.save` (`msg.Cost`) | S→C | `1021/1` | avatar | SCHEMA | `cs/avatar/avatar.proto` |
| `1021/2` | `avatar.unlockSlot` (`msg.Empty`) | C→S | `1021/2` | avatar | SCHEMA | `cs/avatar/avatar.proto` |
| `1021/2` | `avatar.unlockSlot` (`msg.Cost`) | S→C | `1021/2` | avatar | SCHEMA | `cs/avatar/avatar.proto` |
| `1021/3` | `avatar.setSlotName` (`avatar.Up_SetSlotName`) | C→S | `1021/3` | avatar | SCHEMA | `cs/avatar/avatar.proto` |
| `1021/3` | `avatar.setSlotName` (`msg.Empty`) | S→C | `1021/3` | avatar | SCHEMA | `cs/avatar/avatar.proto` |
| `1021/4` | `avatar.setRankSlot` (`msg.AvatarRankSlot`) | C→S | `1021/4` | avatar | SCHEMA | `cs/avatar/avatar.proto` |
| `1021/4` | `avatar.setRankSlot` (`msg.Empty`) | S→C | `1021/4` | avatar | SCHEMA | `cs/avatar/avatar.proto` |
| `1022/1` | `guild_coop_boss.openPanel` (`msg.Empty`) | C→S | `1022/1` | guild_coop_boss | SCHEMA | `cs/guild_coop_boss/guild_coop_boss.proto` |
| `1022/1` | `guild_coop_boss.openPanel` (`guild_coop_boss.Dn_OpenPanel`) | S→C | `1022/1` | guild_coop_boss | SCHEMA | `cs/guild_coop_boss/guild_coop_boss.proto` |
| `1022/2` | `guild_coop_boss.autoBattle` (`cs_common.Up_AutoBattle`) | C→S | `1022/2` | guild_coop_boss | SCHEMA | `cs/guild_coop_boss/guild_coop_boss.proto` |
| `1022/2` | `guild_coop_boss.autoBattle` (`guild_coop_boss.Dn_AutoBattle`) | S→C | `1022/2` | guild_coop_boss | SCHEMA | `cs/guild_coop_boss/guild_coop_boss.proto` |
| `1023/1` | `homestead_template.createTemplate` (`homestead_template.Up_CreateTemplate`) | C→S | `1023/1` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/1` | `homestead_template.createTemplate` (`msg.HomesteadTemplateEntry`) | S→C | `1023/1` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/2` | `homestead_template.setTemplateName` (`homestead_template.Up_SetTemplateName`) | C→S | `1023/2` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/2` | `homestead_template.setTemplateName` (`msg.HomesteadTemplateEntry`) | S→C | `1023/2` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/3` | `homestead_template.delTemplate` (`homestead_template.Up_DelTemplate`) | C→S | `1023/3` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/3` | `homestead_template.delTemplate` (`msg.Empty`) | S→C | `1023/3` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/4` | `homestead_template.review` (`homestead_template.Up_Review`) | C→S | `1023/4` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/4` | `homestead_template.review` (`msg.Empty`) | S→C | `1023/4` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/5` | `homestead_template.addViews` (`string`) | C→S | `1023/5` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/5` | `homestead_template.addViews` (`uint32`) | S→C | `1023/5` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/6` | `homestead_template.addLike` (`string`) | C→S | `1023/6` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/6` | `homestead_template.addLike` (`uint32`) | S→C | `1023/6` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/7` | `homestead_template.delHis` (`string`) | C→S | `1023/7` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/7` | `homestead_template.delHis` (`msg.Empty`) | S→C | `1023/7` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/8` | `homestead_template.refreshSelfHis` (`homestead_template.Up_RefreshSelfHis`) | C→S | `1023/8` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/8` | `homestead_template.refreshSelfHis` (`homestead_template.Dn_RefreshSelfHis`) | S→C | `1023/8` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/9` | `homestead_template.setPreviewPic` (`homestead_template.Up_SetPreviewPic`) | C→S | `1023/9` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/9` | `homestead_template.setPreviewPic` (`msg.Empty`) | S→C | `1023/9` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/10` | `homestead_template.setHisPreviewPic` (`homestead_template.Up_SetHisPreviewPic`) | C→S | `1023/10` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1023/10` | `homestead_template.setHisPreviewPic` (`msg.Empty`) | S→C | `1023/10` | homestead_template | SCHEMA | `cs/homestead_template/homestead_template.proto` |
| `1024/1` | `quest_manager.openPanel` (`uint32`) | C→S | `1024/1` | quest_manager | SCHEMA | `cs/quest_manager/quest_manager.proto` |
| `1024/1` | `quest_manager.openPanel` (`msg.QuestManager`) | S→C | `1024/1` | quest_manager | SCHEMA | `cs/quest_manager/quest_manager.proto` |
| `1024/2` | `quest_manager.recvReward` (`quest_manager.Up_RecvReward`) | C→S | `1024/2` | quest_manager | SCHEMA | `cs/quest_manager/quest_manager.proto` |
| `1024/2` | `quest_manager.recvReward` (`msg.Reward`) | S→C | `1024/2` | quest_manager | SCHEMA | `cs/quest_manager/quest_manager.proto` |
| `1025/1` | `gym_challenge.openPanel` (`uint32`) | C→S | `1025/1` | gym_challenge | SCHEMA | `cs/gym_challenge/gym_challenge.proto` |
| `1025/1` | `gym_challenge.openPanel` (`msg.GymChallenge`) | S→C | `1025/1` | gym_challenge | SCHEMA | `cs/gym_challenge/gym_challenge.proto` |
| `1025/2` | `gym_challenge.startBattle` (`cs_common.Up_StartBattle`) | C→S | `1025/2` | gym_challenge | SCHEMA | `cs/gym_challenge/gym_challenge.proto` |
| `1025/2` | `gym_challenge.startBattle` (`cs_common.Dn_StartBattle`) | S→C | `1025/2` | gym_challenge | SCHEMA | `cs/gym_challenge/gym_challenge.proto` |
| `1025/3` | `gym_challenge.endBattle` (`cs_common.Up_EndBattle`) | C→S | `1025/3` | gym_challenge | SCHEMA | `cs/gym_challenge/gym_challenge.proto` |
| `1025/3` | `gym_challenge.endBattle` (`gym_challenge.Dn_EndBattle`) | S→C | `1025/3` | gym_challenge | SCHEMA | `cs/gym_challenge/gym_challenge.proto` |
| `1026/1` | `snap_bag.oneKeyRecv` (`msg.Empty`) | C→S | `1026/1` | snap_bag | SCHEMA | `cs/snap_bag/snap_bag.proto` |
| `1026/1` | `snap_bag.oneKeyRecv` (`snap_bag.Dn_OneKeyRecv`) | S→C | `1026/1` | snap_bag | SCHEMA | `cs/snap_bag/snap_bag.proto` |
| `1027/1` | `shop.queryShop` (`enumx.ShopType`) | C→S | `1027/1` | shop | DECODED | `cs/shop/shop.proto`; decoded: yes |
| `1027/1` | `shop.queryShop` (`msg.Shop`) | S→C | `1027/1` | shop | DECODED | `cs/shop/shop.proto`; decoded: yes |
| `1027/2` | `shop.buy` (`shop.Up_Buy`) | C→S | `1027/2` | shop | DECODED | `cs/shop/shop.proto`; decoded: yes |
| `1027/2` | `shop.buy` (`msg.CostReward`) | S→C | `1027/2` | shop | DECODED | `cs/shop/shop.proto`; decoded: yes |
| `1027/3` | `shop.refresh` (`enumx.ShopType`) | C→S | `1027/3` | shop | SCHEMA | `cs/shop/shop.proto` |
| `1027/3` | `shop.refresh` (`shop.Dn_Refresh`) | S→C | `1027/3` | shop | SCHEMA | `cs/shop/shop.proto` |
| `1028/1` | `daily_login.openPanel` (`uint32`) | C→S | `1028/1` | daily_login | SCHEMA | `cs/daily_login/daily_login.proto` |
| `1028/1` | `daily_login.openPanel` (`daily_login.Dn_OpenPanel`) | S→C | `1028/1` | daily_login | SCHEMA | `cs/daily_login/daily_login.proto` |
| `1028/2` | `daily_login.recvReward` (`daily_login.Up_RecvReward`) | C→S | `1028/2` | daily_login | SCHEMA | `cs/daily_login/daily_login.proto` |
| `1028/2` | `daily_login.recvReward` (`msg.Reward`) | S→C | `1028/2` | daily_login | SCHEMA | `cs/daily_login/daily_login.proto` |
| `1028/3` | `daily_login.recvAccReward` (`daily_login.Up_RecvAccReward`) | C→S | `1028/3` | daily_login | SCHEMA | `cs/daily_login/daily_login.proto` |
| `1028/3` | `daily_login.recvAccReward` (`msg.Reward`) | S→C | `1028/3` | daily_login | SCHEMA | `cs/daily_login/daily_login.proto` |
| `1029/1` | `mine.queryWaitAtk` (`uint32`) | C→S | `1029/1` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/1` | `mine.queryWaitAtk` (`msg.MineWaitAtk`) | S→C | `1029/1` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/2` | `mine.queryWaitAtkDetail` (`uint32`) | C→S | `1029/2` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/2` | `mine.queryWaitAtkDetail` (`msg.MineWaitAtkDetail`) | S→C | `1029/2` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/3` | `mine.queryWaitDef` (`msg.Empty`) | C→S | `1029/3` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/3` | `mine.queryWaitDef` (`mine.Dn_QueryWaitDef`) | S→C | `1029/3` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/4` | `mine.refreshWaitDef` (`msg.Empty`) | C→S | `1029/4` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/4` | `mine.refreshWaitDef` (`mine.Dn_RefreshWaitDef`) | S→C | `1029/4` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/5` | `mine.startAtk` (`uint32`) | C→S | `1029/5` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/5` | `mine.startAtk` (`mine.Dn_StartAtk`) | S→C | `1029/5` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/6` | `mine.queryAtk` (`mine.Up_MineKey`) | C→S | `1029/6` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/6` | `mine.queryAtk` (`mine.Dn_QueryAtk`) | S→C | `1029/6` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/7` | `mine.assistAtk` (`mine.Up_MineKey`) | C→S | `1029/7` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/7` | `mine.assistAtk` (`mine.Dn_AssistAtk`) | S→C | `1029/7` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/8` | `mine.startDef` (`uint32`) | C→S | `1029/8` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/8` | `mine.startDef` (`mine.Dn_StartDef`) | S→C | `1029/8` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/9` | `mine.queryDef` (`mine.Up_MineKey`) | C→S | `1029/9` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/9` | `mine.queryDef` (`mine.Dn_QueryDef`) | S→C | `1029/9` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/10` | `mine.assistDef` (`mine.Up_MineKey`) | C→S | `1029/10` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/10` | `mine.assistDef` (`mine.Dn_AssistDef`) | S→C | `1029/10` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/11` | `mine.setReinforce` (`mine.Up_SetReinforce`) | C→S | `1029/11` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/11` | `mine.setReinforce` (`msg.Empty`) | S→C | `1029/11` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/12` | `mine.setDefFormationTeam` (`mine.Up_SetDefFormationTeam`) | C→S | `1029/12` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/12` | `mine.setDefFormationTeam` (`msg.Empty`) | S→C | `1029/12` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/13` | `mine.startBattle` (`cs_common.Up_StartBattle`) | C→S | `1029/13` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/13` | `mine.startBattle` (`cs_common.Dn_StartBattle`) | S→C | `1029/13` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/14` | `mine.endBattle` (`cs_common.Up_EndBattle`) | C→S | `1029/14` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/14` | `mine.endBattle` (`mine.Dn_EndBattle`) | S→C | `1029/14` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/15` | `mine.recvAtkReward` (`msg.Empty`) | C→S | `1029/15` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/15` | `mine.recvAtkReward` (`mine.Dn_RecvAtkReward`) | S→C | `1029/15` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/16` | `mine.recvDefReward` (`msg.Empty`) | C→S | `1029/16` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/16` | `mine.recvDefReward` (`mine.Dn_RecvDefReward`) | S→C | `1029/16` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/17` | `mine.reportAssistAtkIMMsg` (`msg.ChatDynMsg`) | C→S | `1029/17` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/17` | `mine.reportAssistAtkIMMsg` (`msg.Empty`) | S→C | `1029/17` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/18` | `mine.reportAssistDefIMMsg` (`msg.ChatDynMsg`) | C→S | `1029/18` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/18` | `mine.reportAssistDefIMMsg` (`msg.Empty`) | S→C | `1029/18` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/19` | `mine.conquerEmptyHole` (`mine.Up_ConquerEmptyHole`) | C→S | `1029/19` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/19` | `mine.conquerEmptyHole` (`msg.Empty`) | S→C | `1029/19` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/20` | `mine.startCoreBattle` (`cs_common.Up_StartBattle`) | C→S | `1029/20` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/20` | `mine.startCoreBattle` (`cs_common.Dn_StartBattle`) | S→C | `1029/20` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/21` | `mine.endCoreBattle` (`cs_common.Up_EndBattle`) | C→S | `1029/21` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/21` | `mine.endCoreBattle` (`mine.Dn_EndCoreBattle`) | S→C | `1029/21` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/22` | `mine.confirmCoreBattle` (`msg.Empty`) | C→S | `1029/22` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1029/22` | `mine.confirmCoreBattle` (`mine.Dn_ConfirmCoreBattle`) | S→C | `1029/22` | mine | SCHEMA | `cs/mine/mine.proto` |
| `1030/1` | `homestead_order.completeOrder` (`homestead_order.Up_CompleteOrder`) | C→S | `1030/1` | homestead_order | SCHEMA | `cs/homestead_order/homestead_order.proto` |
| `1030/1` | `homestead_order.completeOrder` (`homestead_order.Dn_CompleteOrder`) | S→C | `1030/1` | homestead_order | SCHEMA | `cs/homestead_order/homestead_order.proto` |
| `1030/2` | `homestead_order.refreshOrders` (`msg.Empty`) | C→S | `1030/2` | homestead_order | SCHEMA | `cs/homestead_order/homestead_order.proto` |
| `1030/2` | `homestead_order.refreshOrders` (`homestead_order.Dn_RefreshOrders`) | S→C | `1030/2` | homestead_order | SCHEMA | `cs/homestead_order/homestead_order.proto` |
| `1030/3` | `homestead_order.giveUpOrder` (`homestead_order.Up_GiveOrder`) | C→S | `1030/3` | homestead_order | SCHEMA | `cs/homestead_order/homestead_order.proto` |
| `1030/3` | `homestead_order.giveUpOrder` (`homestead_order.Dn_GiveOrder`) | S→C | `1030/3` | homestead_order | SCHEMA | `cs/homestead_order/homestead_order.proto` |
| `1030/4` | `homestead_order.speedUpOrder` (`homestead_order.Up_SpeedUpOrder`) | C→S | `1030/4` | homestead_order | SCHEMA | `cs/homestead_order/homestead_order.proto` |
| `1030/4` | `homestead_order.speedUpOrder` (`homestead_order.Dn_SpeedUpOrder`) | S→C | `1030/4` | homestead_order | SCHEMA | `cs/homestead_order/homestead_order.proto` |
| `1031/1` | `spring_business.upgradeStore` (`msg.Empty`) | C→S | `1031/1` | spring_business | SCHEMA | `cs/spring_business/spring_business.proto` |
| `1031/1` | `spring_business.upgradeStore` (`msg.CostReward`) | S→C | `1031/1` | spring_business | SCHEMA | `cs/spring_business/spring_business.proto` |
| `1031/2` | `spring_business.upgradeFishingRod` (`msg.Empty`) | C→S | `1031/2` | spring_business | SCHEMA | `cs/spring_business/spring_business.proto` |
| `1031/2` | `spring_business.upgradeFishingRod` (`msg.Cost`) | S→C | `1031/2` | spring_business | SCHEMA | `cs/spring_business/spring_business.proto` |
| `1031/3` | `spring_business.sellFish` (`msg.Assets`) | C→S | `1031/3` | spring_business | SCHEMA | `cs/spring_business/spring_business.proto` |
| `1031/3` | `spring_business.sellFish` (`msg.CostReward`) | S→C | `1031/3` | spring_business | SCHEMA | `cs/spring_business/spring_business.proto` |
| `1032/1` | `local_arena.openPanel` (`msg.Empty`) | C→S | `1032/1` | local_arena | DECODED | `cs/local_arena/local_arena.proto`; decoded: yes |
| `1032/1` | `local_arena.openPanel` (`local_arena.Dn_OpenPanel`) | S→C | `1032/1` | local_arena | DECODED | `cs/local_arena/local_arena.proto`; decoded: yes |
| `1032/2` | `local_arena.refreshOppo` (`msg.Empty`) | C→S | `1032/2` | local_arena | DECODED | `cs/local_arena/local_arena.proto`; decoded: yes |
| `1032/2` | `local_arena.refreshOppo` (`local_arena.Dn_RefreshOppo`) | S→C | `1032/2` | local_arena | DECODED | `cs/local_arena/local_arena.proto`; decoded: yes |
| `1032/3` | `local_arena.buyTickets` (`msg.Empty`) | C→S | `1032/3` | local_arena | DECODED | `cs/local_arena/local_arena.proto`; decoded: yes |
| `1032/3` | `local_arena.buyTickets` (`local_arena.Dn_BuyTickets`) | S→C | `1032/3` | local_arena | DECODED | `cs/local_arena/local_arena.proto`; decoded: yes |
| `1032/4` | `local_arena.giveUpOppo` (`msg.Empty`) | C→S | `1032/4` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/4` | `local_arena.giveUpOppo` (`msg.Empty`) | S→C | `1032/4` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/5` | `local_arena.challenge` (`local_arena.Up_Challenge`) | C→S | `1032/5` | local_arena | DECODED | `cs/local_arena/local_arena.proto`; decoded: yes |
| `1032/5` | `local_arena.challenge` (`local_arena.Dn_Battle`) | S→C | `1032/5` | local_arena | DECODED | `cs/local_arena/local_arena.proto`; decoded: yes |
| `1032/6` | `local_arena.setDefence` (`local_arena.Up_SetDefence`) | C→S | `1032/6` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/6` | `local_arena.setDefence` (`msg.CD`) | S→C | `1032/6` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/7` | `local_arena.queryHis` (`msg.Empty`) | C→S | `1032/7` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/7` | `local_arena.queryHis` (`local_arena.Dn_QueryHis`) | S→C | `1032/7` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/8` | `local_arena.queryOppo` (`msg.Empty`) | C→S | `1032/8` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/8` | `local_arena.queryOppo` (`local_arena.Dn_QueryOppo`) | S→C | `1032/8` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/9` | `local_arena.promotionChallenge` (`local_arena.Up_Challenge`) | C→S | `1032/9` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/9` | `local_arena.promotionChallenge` (`local_arena.Dn_Battle`) | S→C | `1032/9` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/10` | `local_arena.queryHundredthScore` (`msg.Empty`) | C→S | `1032/10` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/10` | `local_arena.queryHundredthScore` (`local_arena.Dn_QueryHundredthScore`) | S→C | `1032/10` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/11` | `local_arena.openPromotionPanel` (`cs_common.Up_RankOpenPanel`) | C→S | `1032/11` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/11` | `local_arena.openPromotionPanel` (`cs_common.Dn_RankOpenPanel`) | S→C | `1032/11` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/12` | `local_arena.queryTopScore` (`local_arena.Up_QueryTopScore`) | C→S | `1032/12` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/12` | `local_arena.queryTopScore` (`local_arena.Dn_QueryTopScore`) | S→C | `1032/12` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/13` | `local_arena.queryTopScoreScroll` (`local_arena.Up_QueryTopScoreScroll`) | C→S | `1032/13` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1032/13` | `local_arena.queryTopScoreScroll` (`local_arena.Dn_QueryTopScoreScroll`) | S→C | `1032/13` | local_arena | SCHEMA | `cs/local_arena/local_arena.proto` |
| `1033/1` | `formation.createPreset` (`formation.Up_CreatePreset`) | C→S | `1033/1` | formation | SCHEMA | `cs/formation/formation.proto` |
| `1033/1` | `formation.createPreset` (`msg.PresetFormationEntry`) | S→C | `1033/1` | formation | SCHEMA | `cs/formation/formation.proto` |
| `1033/2` | `formation.updatePreset` (`formation.Up_UpdatePreset`) | C→S | `1033/2` | formation | SCHEMA | `cs/formation/formation.proto` |
| `1033/2` | `formation.updatePreset` (`msg.PresetFormationEntry`) | S→C | `1033/2` | formation | SCHEMA | `cs/formation/formation.proto` |
| `1033/3` | `formation.setPresetName` (`formation.Up_SetPresetName`) | C→S | `1033/3` | formation | SCHEMA | `cs/formation/formation.proto` |
| `1033/3` | `formation.setPresetName` (`msg.PresetFormationEntry`) | S→C | `1033/3` | formation | SCHEMA | `cs/formation/formation.proto` |
| `1033/4` | `formation.topPreset` (`formation.Up_TopPreset`) | C→S | `1033/4` | formation | SCHEMA | `cs/formation/formation.proto` |
| `1033/4` | `formation.topPreset` (`msg.PresetFormationEntry`) | S→C | `1033/4` | formation | SCHEMA | `cs/formation/formation.proto` |
| `1033/5` | `formation.delPreset` (`formation.Up_DelPreset`) | C→S | `1033/5` | formation | SCHEMA | `cs/formation/formation.proto` |
| `1033/5` | `formation.delPreset` (`msg.Empty`) | S→C | `1033/5` | formation | SCHEMA | `cs/formation/formation.proto` |
| `1033/6` | `formation.presetGenCode` (`formation.Up_PresetGenCode`) | C→S | `1033/6` | formation | SCHEMA | `cs/formation/formation.proto` |
| `1033/6` | `formation.presetGenCode` (`msg.PresetFormationEntry`) | S→C | `1033/6` | formation | SCHEMA | `cs/formation/formation.proto` |
| `1034/1` | `collab.startBattle` (`cs_common.Up_StartBattle`) | C→S | `1034/1` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/1` | `collab.startBattle` (`cs_common.Dn_StartBattle`) | S→C | `1034/1` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/2` | `collab.endBattle` (`cs_common.Up_EndBattle`) | C→S | `1034/2` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/2` | `collab.endBattle` (`collab.Dn_EndBattle`) | S→C | `1034/2` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/3` | `collab.moppingUpRepeatSquare` (`collab.Up_MoppingUpRepeatSquare`) | C→S | `1034/3` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/3` | `collab.moppingUpRepeatSquare` (`msg.CostReward`) | S→C | `1034/3` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/4` | `collab.attrLevelUp` (`enumx.CollabAttrType`) | C→S | `1034/4` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/4` | `collab.attrLevelUp` (`collab.Dn_AttrLevelUp`) | S→C | `1034/4` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/5` | `collab.recvIdleReward` (`msg.Empty`) | C→S | `1034/5` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/5` | `collab.recvIdleReward` (`collab.Dn_RecvIdleReward`) | S→C | `1034/5` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/6` | `collab.openPanel` (`msg.Empty`) | C→S | `1034/6` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/6` | `collab.openPanel` (`collab.Dn_OpenPanel`) | S→C | `1034/6` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/7` | `collab.queryIdle` (`msg.Empty`) | C→S | `1034/7` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/7` | `collab.queryIdle` (`collab.Dn_QueryIdle`) | S→C | `1034/7` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/8` | `collab.finishSpecialSquare` (`collab.SquareLocation`) | C→S | `1034/8` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/8` | `collab.finishSpecialSquare` (`msg.Reward`) | S→C | `1034/8` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/9` | `collab.wearBuff` (`collab.Up_WearBuff`) | C→S | `1034/9` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/9` | `collab.wearBuff` (`collab.Dn_WearBuff`) | S→C | `1034/9` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/10` | `collab.enjoyCuisine` (`collab.Up_EnjoyCuisine`) | C→S | `1034/10` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/10` | `collab.enjoyCuisine` (`collab.Dn_EnjoyCuisine`) | S→C | `1034/10` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/11` | `collab.soulLinkTrainComplete` (`collab.Up_SoulLinkTrainComplete`) | C→S | `1034/11` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/11` | `collab.soulLinkTrainComplete` (`collab.Dn_SoulLinkTrainComplete`) | S→C | `1034/11` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/12` | `collab.soulLinkTrainRefresh` (`collab.Up_SoulLinkTrainRefresh`) | C→S | `1034/12` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/12` | `collab.soulLinkTrainRefresh` (`msg.CollabSoulLink`) | S→C | `1034/12` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/13` | `collab.soulLinkTrainLock` (`collab.Up_SoulLinkTrainLock`) | C→S | `1034/13` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/13` | `collab.soulLinkTrainLock` (`msg.Empty`) | S→C | `1034/13` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/14` | `collab.soulLinkPotentialPick` (`collab.Up_SoulLinkPotentialPick`) | C→S | `1034/14` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/14` | `collab.soulLinkPotentialPick` (`collab.Dn_SoulLinkPotentialPick`) | S→C | `1034/14` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/15` | `collab.soulLinkPotentialUse` (`collab.Up_SoulLinkPotentialUse`) | C→S | `1034/15` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/15` | `collab.soulLinkPotentialUse` (`collab.Dn_SoulLinkPotentialUse`) | S→C | `1034/15` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/16` | `collab.soulLinkBreakthroughStartBattle` (`cs_common.Up_StartBattle`) | C→S | `1034/16` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/16` | `collab.soulLinkBreakthroughStartBattle` (`cs_common.Dn_StartBattle`) | S→C | `1034/16` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/17` | `collab.soulLinkBreakthroughEndBattle` (`cs_common.Up_EndBattle`) | C→S | `1034/17` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1034/17` | `collab.soulLinkBreakthroughEndBattle` (`collab.Dn_SoulLinkBreakthroughEndBattle`) | S→C | `1034/17` | collab | SCHEMA | `cs/collab/collab.proto` |
| `1035/1` | `hunt.openPanel` (`msg.Empty`) | C→S | `1035/1` | hunt | SCHEMA | `cs/hunt/hunt.proto` |
| `1035/1` | `hunt.openPanel` (`hunt.Dn_OpenPanel`) | S→C | `1035/1` | hunt | SCHEMA | `cs/hunt/hunt.proto` |
| `1035/2` | `hunt.startBattle` (`msg.Empty`) | C→S | `1035/2` | hunt | SCHEMA | `cs/hunt/hunt.proto` |
| `1035/2` | `hunt.startBattle` (`msg.Empty`) | S→C | `1035/2` | hunt | SCHEMA | `cs/hunt/hunt.proto` |
| `1036/1` | `season_book.recvGlobalShareReward` (`uint32`) | C→S | `1036/1` | season_book | SCHEMA | `cs/season_book/season_book.proto` |
| `1036/1` | `season_book.recvGlobalShareReward` (`msg.Reward`) | S→C | `1036/1` | season_book | SCHEMA | `cs/season_book/season_book.proto` |
| `1036/2` | `season_book.recvPersonalShareReward` (`msg.Empty`) | C→S | `1036/2` | season_book | SCHEMA | `cs/season_book/season_book.proto` |
| `1036/2` | `season_book.recvPersonalShareReward` (`msg.Reward`) | S→C | `1036/2` | season_book | SCHEMA | `cs/season_book/season_book.proto` |
| `1036/3` | `season_book.recvOnePointReward` (`uint32`) | C→S | `1036/3` | season_book | SCHEMA | `cs/season_book/season_book.proto` |
| `1036/3` | `season_book.recvOnePointReward` (`msg.Reward`) | S→C | `1036/3` | season_book | SCHEMA | `cs/season_book/season_book.proto` |
| `1036/4` | `season_book.recvAllPointReward` (`msg.Empty`) | C→S | `1036/4` | season_book | SCHEMA | `cs/season_book/season_book.proto` |
| `1036/4` | `season_book.recvAllPointReward` (`season_book.Dn_RecvAllPointReward`) | S→C | `1036/4` | season_book | SCHEMA | `cs/season_book/season_book.proto` |
| `1036/5` | `season_book.recvPointBoxReward` (`msg.Empty`) | C→S | `1036/5` | season_book | SCHEMA | `cs/season_book/season_book.proto` |
| `1036/5` | `season_book.recvPointBoxReward` (`season_book.Dn_RecvPointBoxReward`) | S→C | `1036/5` | season_book | SCHEMA | `cs/season_book/season_book.proto` |
| `1036/6` | `season_book.openSeasonPanel` (`msg.Empty`) | C→S | `1036/6` | season_book | SCHEMA | `cs/season_book/season_book.proto` |
| `1036/6` | `season_book.openSeasonPanel` (`season_book.Dn_OpenSeasonPanel`) | S→C | `1036/6` | season_book | SCHEMA | `cs/season_book/season_book.proto` |
| `1037/1` | `progression_bar.queryProgress` (`uint32`) | C→S | `1037/1` | progression_bar | SCHEMA | `cs/progression_bar/progression_bar.proto` |
| `1037/1` | `progression_bar.queryProgress` (`progression_bar.Dn_QueryProgress`) | S→C | `1037/1` | progression_bar | SCHEMA | `cs/progression_bar/progression_bar.proto` |
| `1037/2` | `progression_bar.recvReward` (`progression_bar.Up_RecvReward`) | C→S | `1037/2` | progression_bar | SCHEMA | `cs/progression_bar/progression_bar.proto` |
| `1037/2` | `progression_bar.recvReward` (`msg.Reward`) | S→C | `1037/2` | progression_bar | SCHEMA | `cs/progression_bar/progression_bar.proto` |
| `1038/1` | `galaxy_festival.openPanel` (`uint32`) | C→S | `1038/1` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1038/1` | `galaxy_festival.openPanel` (`galaxy_festival.Dn_OpenPanel`) | S→C | `1038/1` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1038/2` | `galaxy_festival.recvReward` (`galaxy_festival.Up_RecvReward`) | C→S | `1038/2` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1038/2` | `galaxy_festival.recvReward` (`msg.Reward`) | S→C | `1038/2` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1038/10` | `galaxy_festival.openPanelPuzzle` (`galaxy_festival.Up_OpenPanelPuzzle`) | C→S | `1038/10` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1038/10` | `galaxy_festival.openPanelPuzzle` (`galaxy_festival.Dn_OpenPanelPuzzle`) | S→C | `1038/10` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1038/11` | `galaxy_festival.knowledgeContestAnswer` (`galaxy_festival.Up_KnowledgeContestAnswer`) | C→S | `1038/11` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1038/11` | `galaxy_festival.knowledgeContestAnswer` (`uint32`) | S→C | `1038/11` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1038/12` | `galaxy_festival.knowledgeContestPreAnswer` (`galaxy_festival.Up_KnowledgeContestPreAnswer`) | C→S | `1038/12` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1038/12` | `galaxy_festival.knowledgeContestPreAnswer` (`galaxy_festival.Dn_KnowledgeContestStat`) | S→C | `1038/12` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1038/13` | `galaxy_festival.miniPlayFinishLevel` (`galaxy_festival.Up_MiniPlayFinishLevel`) | C→S | `1038/13` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1038/13` | `galaxy_festival.miniPlayFinishLevel` (`galaxy_festival.Dn_MiniPlayFinishLevel`) | S→C | `1038/13` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1038/14` | `galaxy_festival.flowerCeremonyFinish` (`galaxy_festival.Up_FlowerCeremonyFinish`) | C→S | `1038/14` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1038/14` | `galaxy_festival.flowerCeremonyFinish` (`msg.Empty`) | S→C | `1038/14` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1038/15` | `galaxy_festival.miniPlayStartLevel` (`galaxy_festival.Up_MiniPlayStartLevel`) | C→S | `1038/15` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1038/15` | `galaxy_festival.miniPlayStartLevel` (`msg.MiniPlayKey`) | S→C | `1038/15` | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `1039/1` | `flag.rmFlag` (`flag.Up_RmFlag`) | C→S | `1039/1` | flag | DECODED | `cs/flag/flag.proto`; decoded: yes |
| `1039/1` | `flag.rmFlag` (`msg.Empty`) | S→C | `1039/1` | flag | DECODED | `cs/flag/flag.proto`; decoded: yes |
| `1040/1` | `boss_race.openPanel` (`msg.Empty`) | C→S | `1040/1` | boss_race | DECODED | `cs/boss_race/boss_race.proto`; decoded: yes |
| `1040/1` | `boss_race.openPanel` (`boss_race.Dn_OpenPanel`) | S→C | `1040/1` | boss_race | DECODED | `cs/boss_race/boss_race.proto`; decoded: yes |
| `1040/2` | `boss_race.autoBattle` (`cs_common.Up_AutoBattle`) | C→S | `1040/2` | boss_race | DECODED | `cs/boss_race/boss_race.proto`; decoded: yes |
| `1040/2` | `boss_race.autoBattle` (`boss_race.Dn_AutoBattle`) | S→C | `1040/2` | boss_race | DECODED | `cs/boss_race/boss_race.proto`; decoded: yes |
| `1040/3` | `boss_race.buyTickets` (`msg.Empty`) | C→S | `1040/3` | boss_race | SCHEMA | `cs/boss_race/boss_race.proto` |
| `1040/3` | `boss_race.buyTickets` (`boss_race.Dn_BuyTickets`) | S→C | `1040/3` | boss_race | SCHEMA | `cs/boss_race/boss_race.proto` |
| `1041/1` | `harvest_god.openPanel` (`harvest_god.Up_OpenPanel`) | C→S | `1041/1` | harvest_god | SCHEMA | `cs/harvest_god/harvest_god.proto` |
| `1041/1` | `harvest_god.openPanel` (`harvest_god.Dn_OpenPanel`) | S→C | `1041/1` | harvest_god | SCHEMA | `cs/harvest_god/harvest_god.proto` |
| `1041/2` | `harvest_god.autoBattle` (`harvest_god.Up_AutoBattle`) | C→S | `1041/2` | harvest_god | SCHEMA | `cs/harvest_god/harvest_god.proto` |
| `1041/2` | `harvest_god.autoBattle` (`harvest_god.Dn_AutoBattle`) | S→C | `1041/2` | harvest_god | SCHEMA | `cs/harvest_god/harvest_god.proto` |
| `1041/3` | `harvest_god.loadBossHp` (`harvest_god.Up_LoadBossHp`) | C→S | `1041/3` | harvest_god | SCHEMA | `cs/harvest_god/harvest_god.proto` |
| `1041/3` | `harvest_god.loadBossHp` (`harvest_god.Dn_LoadBossHp`) | S→C | `1041/3` | harvest_god | SCHEMA | `cs/harvest_god/harvest_god.proto` |
| `1041/4` | `harvest_god.showKilled` (`uint32`) | C→S | `1041/4` | harvest_god | SCHEMA | `cs/harvest_god/harvest_god.proto` |
| `1041/4` | `harvest_god.showKilled` (`msg.Empty`) | S→C | `1041/4` | harvest_god | SCHEMA | `cs/harvest_god/harvest_god.proto` |
| `1041/5` | `harvest_god.buyTickets` (`uint32`) | C→S | `1041/5` | harvest_god | SCHEMA | `cs/harvest_god/harvest_god.proto` |
| `1041/5` | `harvest_god.buyTickets` (`harvest_god.Dn_BuyTickets`) | S→C | `1041/5` | harvest_god | SCHEMA | `cs/harvest_god/harvest_god.proto` |
| `1041/6` | `harvest_god.openAchvPanel` (`harvest_god.Up_OpenAchvPanel`) | C→S | `1041/6` | harvest_god | SCHEMA | `cs/harvest_god/harvest_god.proto` |
| `1041/6` | `harvest_god.openAchvPanel` (`harvest_god.Dn_OpenAchvPanel`) | S→C | `1041/6` | harvest_god | SCHEMA | `cs/harvest_god/harvest_god.proto` |
| `1042/1` | `ocean_trade.openPanel` (`msg.Empty`) | C→S | `1042/1` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/1` | `ocean_trade.openPanel` (`ocean_trade.Dn_OpenPanel`) | S→C | `1042/1` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/2` | `ocean_trade.moveToCity` (`enumx.OceanTradeCity`) | C→S | `1042/2` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/2` | `ocean_trade.moveToCity` (`ocean_trade.Dn_MoveToCity`) | S→C | `1042/2` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/3` | `ocean_trade.nextRound` (`msg.Empty`) | C→S | `1042/3` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/3` | `ocean_trade.nextRound` (`ocean_trade.Dn_NextRound`) | S→C | `1042/3` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/4` | `ocean_trade.enterCurCity` (`msg.Empty`) | C→S | `1042/4` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/4` | `ocean_trade.enterCurCity` (`ocean_trade.Dn_EnterCurCity`) | S→C | `1042/4` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/5` | `ocean_trade.buy` (`ocean_trade.Up_BuySell`) | C→S | `1042/5` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/5` | `ocean_trade.buy` (`msg.CostReward`) | S→C | `1042/5` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/6` | `ocean_trade.sell` (`ocean_trade.Up_BuySell`) | C→S | `1042/6` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/6` | `ocean_trade.sell` (`msg.CostReward`) | S→C | `1042/6` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/7` | `ocean_trade.sellPriceUp` (`msg.Empty`) | C→S | `1042/7` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/7` | `ocean_trade.sellPriceUp` (`ocean_trade.Dn_PriceUpDown`) | S→C | `1042/7` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/8` | `ocean_trade.buyPriceDown` (`msg.Empty`) | C→S | `1042/8` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/8` | `ocean_trade.buyPriceDown` (`ocean_trade.Dn_PriceUpDown`) | S→C | `1042/8` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/9` | `ocean_trade.startBattle` (`cs_common.Up_StartBattle`) | C→S | `1042/9` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/9` | `ocean_trade.startBattle` (`cs_common.Dn_StartBattle`) | S→C | `1042/9` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/10` | `ocean_trade.endBattle` (`cs_common.Up_EndBattle`) | C→S | `1042/10` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/10` | `ocean_trade.endBattle` (`ocean_trade.Dn_EndBattle`) | S→C | `1042/10` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/11` | `ocean_trade.changeDriveHero` (`ocean_trade.Up_ChangeHero`) | C→S | `1042/11` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/11` | `ocean_trade.changeDriveHero` (`msg.Empty`) | S→C | `1042/11` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/12` | `ocean_trade.finishRequest` (`uint32`) | C→S | `1042/12` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/12` | `ocean_trade.finishRequest` (`ocean_trade.Dn_FinishRequest`) | S→C | `1042/12` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/13` | `ocean_trade.acceptTraveler` (`ocean_trade.Up_ChangeTraveler`) | C→S | `1042/13` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/13` | `ocean_trade.acceptTraveler` (`msg.Empty`) | S→C | `1042/13` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/14` | `ocean_trade.verifyEvent` (`uint32`) | C→S | `1042/14` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/14` | `ocean_trade.verifyEvent` (`ocean_trade.Dn_VerifyEvent`) | S→C | `1042/14` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/15` | `ocean_trade.openRoundHisPanel` (`msg.Empty`) | C→S | `1042/15` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/15` | `ocean_trade.openRoundHisPanel` (`ocean_trade.Dn_OpenRoundHisPanel`) | S→C | `1042/15` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/16` | `ocean_trade.queryAllRequests` (`msg.Empty`) | C→S | `1042/16` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/16` | `ocean_trade.queryAllRequests` (`ocean_trade.Dn_QueryAllRequests`) | S→C | `1042/16` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/17` | `ocean_trade.removeTraveler` (`ocean_trade.Up_ChangeTraveler`) | C→S | `1042/17` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/17` | `ocean_trade.removeTraveler` (`msg.Empty`) | S→C | `1042/17` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/18` | `ocean_trade.queryPriceDiscovery` (`msg.Empty`) | C→S | `1042/18` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/18` | `ocean_trade.queryPriceDiscovery` (`ocean_trade.Dn_QueryPriceDiscovery`) | S→C | `1042/18` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/19` | `ocean_trade.like` (`ocean_trade.Up_Like`) | C→S | `1042/19` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1042/19` | `ocean_trade.like` (`ocean_trade.Dn_Like`) | S→C | `1042/19` | ocean_trade | SCHEMA | `cs/ocean_trade/ocean_trade.proto` |
| `1043/1` | `friend.openPanel` (`enumx.FriendListSortType`) | C→S | `1043/1` | friend | DECODED | `cs/friend/friend.proto`; decoded: yes |
| `1043/1` | `friend.openPanel` (`friend.Dn_OpenPanel`) | S→C | `1043/1` | friend | DECODED | `cs/friend/friend.proto`; decoded: yes |
| `1043/2` | `friend.openManagePanel` (`msg.Empty`) | C→S | `1043/2` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/2` | `friend.openManagePanel` (`friend.Dn_OpenManagePanel`) | S→C | `1043/2` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/3` | `friend.addFriend` (`int64`) | C→S | `1043/3` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/3` | `friend.addFriend` (`msg.Empty`) | S→C | `1043/3` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/4` | `friend.rmFriend` (`int64`) | C→S | `1043/4` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/4` | `friend.rmFriend` (`msg.Empty`) | S→C | `1043/4` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/5` | `friend.searchUser` (`string`) | C→S | `1043/5` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/5` | `friend.searchUser` (`friend.Dn_SearchList`) | S→C | `1043/5` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/6` | `friend.acceptApply` (`int64`) | C→S | `1043/6` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/6` | `friend.acceptApply` (`msg.Empty`) | S→C | `1043/6` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/7` | `friend.rejectApply` (`int64`) | C→S | `1043/7` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/7` | `friend.rejectApply` (`msg.Empty`) | S→C | `1043/7` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/8` | `friend.acceptAllApplies` (`msg.Empty`) | C→S | `1043/8` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/8` | `friend.acceptAllApplies` (`friend.Dn_AcceptAllApplies`) | S→C | `1043/8` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/9` | `friend.rejectAllApplies` (`msg.Empty`) | C→S | `1043/9` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/9` | `friend.rejectAllApplies` (`msg.Empty`) | S→C | `1043/9` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/10` | `friend.openBlacklistPanel` (`msg.Empty`) | C→S | `1043/10` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/10` | `friend.openBlacklistPanel` (`friend.Dn_OpenBlackList`) | S→C | `1043/10` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/11` | `friend.addBlacklist` (`int64`) | C→S | `1043/11` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/11` | `friend.addBlacklist` (`msg.Empty`) | S→C | `1043/11` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/12` | `friend.rmBlacklist` (`int64`) | C→S | `1043/12` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/12` | `friend.rmBlacklist` (`msg.Empty`) | S→C | `1043/12` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/13` | `friend.recommendFriend` (`msg.Empty`) | C→S | `1043/13` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/13` | `friend.recommendFriend` (`friend.Dn_Recommend`) | S→C | `1043/13` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/14` | `friend.presentGift` (`int64`) | C→S | `1043/14` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/14` | `friend.presentGift` (`msg.Empty`) | S→C | `1043/14` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/15` | `friend.receiveGift` (`int64`) | C→S | `1043/15` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/15` | `friend.receiveGift` (`uint32`) | S→C | `1043/15` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/16` | `friend.oneKeyGiftReward` (`msg.Empty`) | C→S | `1043/16` | friend | DECODED | `cs/friend/friend.proto`; decoded: yes |
| `1043/16` | `friend.oneKeyGiftReward` (`friend.Dn_OneKeyGiftReward`) | S→C | `1043/16` | friend | DECODED | `cs/friend/friend.proto`; decoded: yes |
| `1043/17` | `friend.recvGiftBoxReward` (`msg.Empty`) | C→S | `1043/17` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1043/17` | `friend.recvGiftBoxReward` (`friend.Dn_RecvGiftBoxReward`) | S→C | `1043/17` | friend | SCHEMA | `cs/friend/friend.proto` |
| `1044/1` | `mall.openPanel` (`msg.Empty`) | C→S | `1044/1` | mall | DECODED | `cs/mall/mall.proto`; decoded: yes |
| `1044/1` | `mall.openPanel` (`mall.Dn_OpenPanel`) | S→C | `1044/1` | mall | DECODED | `cs/mall/mall.proto`; decoded: yes |
| `1044/2` | `mall.buy` (`mall.Up_BuyGood`) | C→S | `1044/2` | mall | SCHEMA | `cs/mall/mall.proto` |
| `1044/2` | `mall.buy` (`msg.CostReward`) | S→C | `1044/2` | mall | SCHEMA | `cs/mall/mall.proto` |
| `1044/3` | `mall.multiBuy` (`mall.Up_MultiBuy`) | C→S | `1044/3` | mall | SCHEMA | `cs/mall/mall.proto` |
| `1044/3` | `mall.multiBuy` (`msg.CostReward`) | S→C | `1044/3` | mall | SCHEMA | `cs/mall/mall.proto` |
| `1044/4` | `mall.selectEntries` (`mall.Up_SelectEntries`) | C→S | `1044/4` | mall | SCHEMA | `cs/mall/mall.proto` (hot update 1463096 only) |
| `1044/4` | `mall.selectEntries` (`msg.Empty`) | S→C | `1044/4` | mall | SCHEMA | `cs/mall/mall.proto` (hot update 1463096 only) |
| `1045/1` | `guild_boss.openPanel` (`msg.Empty`) | C→S | `1045/1` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1045/1` | `guild_boss.openPanel` (`guild_boss.Dn_OpenPanel`) | S→C | `1045/1` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1045/2` | `guild_boss.exitPanel` (`msg.Empty`) | C→S | `1045/2` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1045/2` | `guild_boss.exitPanel` (`msg.Empty`) | S→C | `1045/2` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1045/3` | `guild_boss.autoBattle` (`cs_common.Up_AutoBattle`) | C→S | `1045/3` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1045/3` | `guild_boss.autoBattle` (`cs_common.Dn_AutoBattle`) | S→C | `1045/3` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1045/4` | `guild_boss.recvReward` (`msg.Empty`) | C→S | `1045/4` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1045/4` | `guild_boss.recvReward` (`guild_boss.Dn_RecvReward`) | S→C | `1045/4` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1045/5` | `guild_boss.openQuestPanel` (`msg.Empty`) | C→S | `1045/5` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1045/5` | `guild_boss.openQuestPanel` (`guild_boss.Dn_OpenQuestPanel`) | S→C | `1045/5` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1045/6` | `guild_boss.openReportPanel` (`msg.Empty`) | C→S | `1045/6` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1045/6` | `guild_boss.openReportPanel` (`guild_boss.Dn_OpenReportPanel`) | S→C | `1045/6` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1045/7` | `guild_boss.openRewardPanel` (`msg.Empty`) | C→S | `1045/7` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1045/7` | `guild_boss.openRewardPanel` (`guild_boss.Dn_OpenRewardPanel`) | S→C | `1045/7` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1045/8` | `guild_boss.recvDailyReward` (`msg.Empty`) | C→S | `1045/8` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1045/8` | `guild_boss.recvDailyReward` (`msg.Reward`) | S→C | `1045/8` | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `1046/1` | `bingo.openPanel` (`msg.Empty`) | C→S | `1046/1` | bingo | SCHEMA | `cs/bingo/bingo.proto` |
| `1046/1` | `bingo.openPanel` (`bingo.Dn_OpenPanel`) | S→C | `1046/1` | bingo | SCHEMA | `cs/bingo/bingo.proto` |
| `1046/2` | `bingo.uncover` (`uint32`) | C→S | `1046/2` | bingo | SCHEMA | `cs/bingo/bingo.proto` |
| `1046/2` | `bingo.uncover` (`bingo.Dn_Uncover`) | S→C | `1046/2` | bingo | SCHEMA | `cs/bingo/bingo.proto` |
| `1046/3` | `bingo.oneKeyUncover` (`msg.Empty`) | C→S | `1046/3` | bingo | SCHEMA | `cs/bingo/bingo.proto` |
| `1046/3` | `bingo.oneKeyUncover` (`bingo.Dn_OneKeyUncover`) | S→C | `1046/3` | bingo | SCHEMA | `cs/bingo/bingo.proto` |
| `1046/4` | `bingo.recvRewards` (`msg.Empty`) | C→S | `1046/4` | bingo | SCHEMA | `cs/bingo/bingo.proto` |
| `1046/4` | `bingo.recvRewards` (`msg.Reward`) | S→C | `1046/4` | bingo | SCHEMA | `cs/bingo/bingo.proto` |
| `1046/5` | `bingo.setLottoNumber` (`uint32`) | C→S | `1046/5` | bingo | SCHEMA | `cs/bingo/bingo.proto` |
| `1046/5` | `bingo.setLottoNumber` (`msg.Empty`) | S→C | `1046/5` | bingo | SCHEMA | `cs/bingo/bingo.proto` |
| `1046/6` | `bingo.matchFlipFlip` (`bingo.Up_MatchFlip`) | C→S | `1046/6` | bingo | SCHEMA | `cs/bingo/bingo.proto` |
| `1046/6` | `bingo.matchFlipFlip` (`msg.Empty`) | S→C | `1046/6` | bingo | SCHEMA | `cs/bingo/bingo.proto` |
| `1046/7` | `bingo.matchFlipRecvReward` (`uint32`) | C→S | `1046/7` | bingo | SCHEMA | `cs/bingo/bingo.proto` |
| `1046/7` | `bingo.matchFlipRecvReward` (`msg.Reward`) | S→C | `1046/7` | bingo | SCHEMA | `cs/bingo/bingo.proto` |
| `1047/1` | `tower_raid.openPanel` (`uint32`) | C→S | `1047/1` | tower_raid | SCHEMA | `cs/tower_raid/tower_raid.proto` |
| `1047/1` | `tower_raid.openPanel` (`tower_raid.Dn_OpenPanel`) | S→C | `1047/1` | tower_raid | SCHEMA | `cs/tower_raid/tower_raid.proto` |
| `1047/2` | `tower_raid.startBattle` (`msg.Empty`) | C→S | `1047/2` | tower_raid | SCHEMA | `cs/tower_raid/tower_raid.proto` |
| `1047/2` | `tower_raid.startBattle` (`msg.Empty`) | S→C | `1047/2` | tower_raid | SCHEMA | `cs/tower_raid/tower_raid.proto` |
| `1047/3` | `tower_raid.query` (`tower_raid.Up_Query`) | C→S | `1047/3` | tower_raid | SCHEMA | `cs/tower_raid/tower_raid.proto` |
| `1047/3` | `tower_raid.query` (`tower_raid.Dn_Query`) | S→C | `1047/3` | tower_raid | SCHEMA | `cs/tower_raid/tower_raid.proto` |
| `1048/1` | `guild_order.openPanel` (`msg.Empty`) | C→S | `1048/1` | guild_order | SCHEMA | `cs/guild_order/guild_order.proto` |
| `1048/1` | `guild_order.openPanel` (`guild_order.Dn_OpenPanel`) | S→C | `1048/1` | guild_order | SCHEMA | `cs/guild_order/guild_order.proto` |
| `1048/2` | `guild_order.submit` (`uint32`) | C→S | `1048/2` | guild_order | SCHEMA | `cs/guild_order/guild_order.proto` |
| `1048/2` | `guild_order.submit` (`guild_order.Dn_Submit`) | S→C | `1048/2` | guild_order | SCHEMA | `cs/guild_order/guild_order.proto` |
| `1048/3` | `guild_order.recvReward` (`uint32`) | C→S | `1048/3` | guild_order | SCHEMA | `cs/guild_order/guild_order.proto` |
| `1048/3` | `guild_order.recvReward` (`msg.Reward`) | S→C | `1048/3` | guild_order | SCHEMA | `cs/guild_order/guild_order.proto` |
| `1049/1` | `wish_hub.openPanel` (`uint32`) | C→S | `1049/1` | wish_hub | SCHEMA | `cs/wish_hub/wish_hub.proto` |
| `1049/1` | `wish_hub.openPanel` (`wish_hub.Dn_OpenPanel`) | S→C | `1049/1` | wish_hub | SCHEMA | `cs/wish_hub/wish_hub.proto` |
| `1049/2` | `wish_hub.setGift` (`wish_hub.Up_SetGift`) | C→S | `1049/2` | wish_hub | SCHEMA | `cs/wish_hub/wish_hub.proto` |
| `1049/2` | `wish_hub.setGift` (`msg.Empty`) | S→C | `1049/2` | wish_hub | SCHEMA | `cs/wish_hub/wish_hub.proto` |
| `1049/3` | `wish_hub.presentGift` (`wish_hub.Up_PresentGift`) | C→S | `1049/3` | wish_hub | SCHEMA | `cs/wish_hub/wish_hub.proto` |
| `1049/3` | `wish_hub.presentGift` (`wish_hub.Dn_PresentGift`) | S→C | `1049/3` | wish_hub | SCHEMA | `cs/wish_hub/wish_hub.proto` |
| `1049/4` | `wish_hub.querySlot` (`uint32`) | C→S | `1049/4` | wish_hub | SCHEMA | `cs/wish_hub/wish_hub.proto` |
| `1049/4` | `wish_hub.querySlot` (`wish_hub.Dn_QuerySlot`) | S→C | `1049/4` | wish_hub | SCHEMA | `cs/wish_hub/wish_hub.proto` |
| `1049/5` | `wish_hub.queryHis` (`uint32`) | C→S | `1049/5` | wish_hub | SCHEMA | `cs/wish_hub/wish_hub.proto` |
| `1049/5` | `wish_hub.queryHis` (`wish_hub.Dn_QueryHis`) | S→C | `1049/5` | wish_hub | SCHEMA | `cs/wish_hub/wish_hub.proto` |
| `1050/1` | `deck.openPanel` (`msg.Empty`) | C→S | `1050/1` | deck | SCHEMA | `cs/deck/deck.proto` |
| `1050/1` | `deck.openPanel` (`deck.Dn_OpenPanel`) | S→C | `1050/1` | deck | SCHEMA | `cs/deck/deck.proto` |
| `1050/2` | `deck.recvCollectionReward` (`msg.Empty`) | C→S | `1050/2` | deck | SCHEMA | `cs/deck/deck.proto` |
| `1050/2` | `deck.recvCollectionReward` (`deck.Dn_RecvCollectionReward`) | S→C | `1050/2` | deck | SCHEMA | `cs/deck/deck.proto` |
| `1050/3` | `deck.recvQualityReward` (`msg.Empty`) | C→S | `1050/3` | deck | SCHEMA | `cs/deck/deck.proto` |
| `1050/3` | `deck.recvQualityReward` (`deck.Dn_RecvQualityReward`) | S→C | `1050/3` | deck | SCHEMA | `cs/deck/deck.proto` |
| `1050/4` | `deck.matchBattle` (`deck.Up_MatchBattle`) | C→S | `1050/4` | deck | SCHEMA | `cs/deck/deck.proto` |
| `1050/4` | `deck.matchBattle` (`deck.Dn_MatchBattle`) | S→C | `1050/4` | deck | SCHEMA | `cs/deck/deck.proto` |
| `1050/5` | `deck.startBattle` (`deck.Up_StartBattle`) | C→S | `1050/5` | deck | SCHEMA | `cs/deck/deck.proto` |
| `1050/5` | `deck.startBattle` (`cs_common.Dn_StartBattle`) | S→C | `1050/5` | deck | SCHEMA | `cs/deck/deck.proto` |
| `1050/6` | `deck.endBattle` (`cs_common.Up_EndBattle`) | C→S | `1050/6` | deck | SCHEMA | `cs/deck/deck.proto` |
| `1050/6` | `deck.endBattle` (`deck.Dn_EndBattle`) | S→C | `1050/6` | deck | SCHEMA | `cs/deck/deck.proto` |
| `1050/7` | `deck.queryHis` (`msg.Empty`) | C→S | `1050/7` | deck | SCHEMA | `cs/deck/deck.proto` |
| `1050/7` | `deck.queryHis` (`deck.Dn_QueryHis`) | S→C | `1050/7` | deck | SCHEMA | `cs/deck/deck.proto` |
| `1051/1` | `vip.receive` (`vip.Up_Receive`) | C→S | `1051/1` | vip | SCHEMA | `cs/vip/vip.proto` |
| `1051/1` | `vip.receive` (`msg.Reward`) | S→C | `1051/1` | vip | SCHEMA | `cs/vip/vip.proto` |
| `1052/1` | `void_rent.openHeroPanel` (`uint32`) | C→S | `1052/1` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1052/1` | `void_rent.openHeroPanel` (`void_rent.Dn_OpenHeroPanel`) | S→C | `1052/1` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1052/2` | `void_rent.apply` (`void_rent.Up_Apply`) | C→S | `1052/2` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1052/2` | `void_rent.apply` (`msg.Empty`) | S→C | `1052/2` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1052/3` | `void_rent.cancel` (`void_rent.Up_Cancel`) | C→S | `1052/3` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1052/3` | `void_rent.cancel` (`msg.Empty`) | S→C | `1052/3` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1052/4` | `void_rent.thanks` (`void_rent.Up_Thanks`) | C→S | `1052/4` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1052/4` | `void_rent.thanks` (`msg.Empty`) | S→C | `1052/4` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1052/5` | `void_rent.openLendPanel` (`msg.Empty`) | C→S | `1052/5` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1052/5` | `void_rent.openLendPanel` (`void_rent.Dn_OpenLendPanel`) | S→C | `1052/5` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1052/6` | `void_rent.reply` (`void_rent.Up_Reply`) | C→S | `1052/6` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1052/6` | `void_rent.reply` (`void_rent.Dn_Reply`) | S→C | `1052/6` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1052/7` | `void_rent.oneKeyReply` (`bool`) | C→S | `1052/7` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1052/7` | `void_rent.oneKeyReply` (`void_rent.Dn_OneKeyReply`) | S→C | `1052/7` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1052/8` | `void_rent.setAlwaysApprove` (`bool`) | C→S | `1052/8` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1052/8` | `void_rent.setAlwaysApprove` (`void_rent.Dn_SetAlwaysApprove`) | S→C | `1052/8` | void_rent | SCHEMA | `cs/void_rent/void_rent.proto` |
| `1053/1` | `schedule.openPanel` (`msg.Empty`) | C→S | `1053/1` | schedule | SCHEMA | `cs/schedule/schedule.proto` |
| `1053/1` | `schedule.openPanel` (`schedule.Dn_OpenPanel`) | S→C | `1053/1` | schedule | SCHEMA | `cs/schedule/schedule.proto` |
| `1054/1` | `puzzle.startMiniPlay` (`uint32`) | C→S | `1054/1` | puzzle | SCHEMA | `cs/puzzle/puzzle.proto` |
| `1054/1` | `puzzle.startMiniPlay` (`msg.MiniPlayKey`) | S→C | `1054/1` | puzzle | SCHEMA | `cs/puzzle/puzzle.proto` |
| `1054/2` | `puzzle.endMiniPlay` (`uint32`) | C→S | `1054/2` | puzzle | SCHEMA | `cs/puzzle/puzzle.proto` |
| `1054/2` | `puzzle.endMiniPlay` (`msg.Empty`) | S→C | `1054/2` | puzzle | SCHEMA | `cs/puzzle/puzzle.proto` |
| `1055/1` | `hraid.move` (`cs_mapx.Up_Move`) | C→S | `1055/1` | hraid | DECODED | `cs/hraid/hraid.proto`; decoded: yes |
| `1055/1` | `hraid.move` (`cs_mapx.Dn_Move`) | S→C | `1055/1` | hraid | DECODED | `cs/hraid/hraid.proto`; decoded: yes |
| `1055/2` | `hraid.recvTreasure` (`cs_mapx.Up_RecvTreasure`) | C→S | `1055/2` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/2` | `hraid.recvTreasure` (`cs_mapx.Dn_RecvTreasure`) | S→C | `1055/2` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/3` | `hraid.bpClickObj` (`cs_mapx.Up_BpClickObj`) | C→S | `1055/3` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/3` | `hraid.bpClickObj` (`cs_mapx.Dn_BpClickObj`) | S→C | `1055/3` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/4` | `hraid.startWildMonsterBattle` (`cs_mapx.Up_StartWildMonsterBattle`) | C→S | `1055/4` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/4` | `hraid.startWildMonsterBattle` (`cs_mapx.Dn_StartWildMonsterBattle`) | S→C | `1055/4` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/5` | `hraid.endWildMonsterBattle` (`cs_mapx.Up_EndWildMonsterBattle`) | C→S | `1055/5` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/5` | `hraid.endWildMonsterBattle` (`cs_mapx.Dn_EndWildMonsterBattle`) | S→C | `1055/5` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/6` | `hraid.moveObject` (`cs_mapx.Up_MoveObject`) | C→S | `1055/6` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/6` | `hraid.moveObject` (`msg.Empty`) | S→C | `1055/6` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/7` | `hraid.stroke` (`cs_mapx.Up_Stroke`) | C→S | `1055/7` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/7` | `hraid.stroke` (`msg.Empty`) | S→C | `1055/7` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/8` | `hraid.unlockSpecFog` (`cs_mapx.Up_UnlockSpecFog`) | C→S | `1055/8` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/8` | `hraid.unlockSpecFog` (`msg.Empty`) | S→C | `1055/8` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/9` | `hraid.moveInRange` (`cs_mapx.Up_MoveInRange`) | C→S | `1055/9` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/9` | `hraid.moveInRange` (`msg.Empty`) | S→C | `1055/9` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/10` | `hraid.moveInBpRange` (`cs_mapx.Up_MoveInBpRange`) | C→S | `1055/10` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/10` | `hraid.moveInBpRange` (`cs_mapx.Dn_MoveInBpRange`) | S→C | `1055/10` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/11` | `hraid.moveOutBpRange` (`cs_mapx.Up_MoveOutBpRange`) | C→S | `1055/11` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/11` | `hraid.moveOutBpRange` (`cs_mapx.Dn_MoveOutBpRange`) | S→C | `1055/11` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/12` | `hraid.overwhelmWildMonster` (`cs_mapx.Up_OverwhelmWildMonster`) | C→S | `1055/12` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/12` | `hraid.overwhelmWildMonster` (`cs_mapx.Dn_OverwhelmWildMonster`) | S→C | `1055/12` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/13` | `hraid.finishRace` (`cs_mapx.Up_FinishRace`) | C→S | `1055/13` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/13` | `hraid.finishRace` (`cs_mapx.Dn_FinishRace`) | S→C | `1055/13` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/14` | `hraid.bpReset` (`cs_mapx.Up_BpReset`) | C→S | `1055/14` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/14` | `hraid.bpReset` (`cs_mapx.Dn_BpReset`) | S→C | `1055/14` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/15` | `hraid.addMapBuff` (`cs_mapx.Up_AddMapBuff`) | C→S | `1055/15` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/15` | `hraid.addMapBuff` (`msg.Empty`) | S→C | `1055/15` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/16` | `hraid.transport` (`cs_mapx.Up_Transport`) | C→S | `1055/16` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/16` | `hraid.transport` (`msg.MapLocx`) | S→C | `1055/16` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/17` | `hraid.activateTransport` (`cs_mapx.Up_ActivateTransport`) | C→S | `1055/17` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/17` | `hraid.activateTransport` (`cs_mapx.Dn_ActivateTransport`) | S→C | `1055/17` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/18` | `hraid.jumpToLoc` (`cs_mapx.Up_JumpToLoc`) | C→S | `1055/18` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/18` | `hraid.jumpToLoc` (`msg.Empty`) | S→C | `1055/18` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/19` | `hraid.delMapBuff` (`cs_mapx.Up_DelMapBuff`) | C→S | `1055/19` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/19` | `hraid.delMapBuff` (`msg.Empty`) | S→C | `1055/19` | hraid | SCHEMA | `cs/hraid/hraid.proto` |
| `1055/20` | `hraid.exit` (`cs_mapx.Up_Exit`) | C→S | `1055/20` | hraid | DECODED | `cs/hraid/hraid.proto`; decoded: yes |
| `1055/20` | `hraid.exit` (`cs_mapx.Dn_Exit`) | S→C | `1055/20` | hraid | DECODED | `cs/hraid/hraid.proto`; decoded: yes |
| `1056/1` | `magic_talent_tower.openPanel` (`msg.Empty`) | C→S | `1056/1` | magic_talent_tower | DECODED | `cs/magic_talent_tower/magic_talent_tower.proto`; decoded: yes |
| `1056/1` | `magic_talent_tower.openPanel` (`magic_talent_tower.Dn_OpenPanel`) | S→C | `1056/1` | magic_talent_tower | DECODED | `cs/magic_talent_tower/magic_talent_tower.proto`; decoded: yes |
| `1056/2` | `magic_talent_tower.queryAssistHeroes` (`uint32`) | C→S | `1056/2` | magic_talent_tower | DECODED | `cs/magic_talent_tower/magic_talent_tower.proto`; decoded: yes |
| `1056/2` | `magic_talent_tower.queryAssistHeroes` (`magic_talent_tower.Dn_QueryAssistHeroes`) | S→C | `1056/2` | magic_talent_tower | DECODED | `cs/magic_talent_tower/magic_talent_tower.proto`; decoded: yes |
| `1056/3` | `magic_talent_tower.autoBattle` (`magic_talent_tower.Up_AutoBattle`) | C→S | `1056/3` | magic_talent_tower | DECODED | `cs/magic_talent_tower/magic_talent_tower.proto`; decoded: yes |
| `1056/3` | `magic_talent_tower.autoBattle` (`magic_talent_tower.Dn_AutoBattle`) | S→C | `1056/3` | magic_talent_tower | DECODED | `cs/magic_talent_tower/magic_talent_tower.proto`; decoded: yes |
| `1056/4` | `magic_talent_tower.sweep` (`magic_talent_tower.Up_Sweep`) | C→S | `1056/4` | magic_talent_tower | DECODED | `cs/magic_talent_tower/magic_talent_tower.proto`; decoded: yes |
| `1056/4` | `magic_talent_tower.sweep` (`magic_talent_tower.Dn_Sweep`) | S→C | `1056/4` | magic_talent_tower | DECODED | `cs/magic_talent_tower/magic_talent_tower.proto`; decoded: yes |
| `1056/5` | `magic_talent_tower.recvAssistRewards` (`msg.Empty`) | C→S | `1056/5` | magic_talent_tower | SCHEMA | `cs/magic_talent_tower/magic_talent_tower.proto` |
| `1056/5` | `magic_talent_tower.recvAssistRewards` (`magic_talent_tower.Dn_RecvAssistRewards`) | S→C | `1056/5` | magic_talent_tower | SCHEMA | `cs/magic_talent_tower/magic_talent_tower.proto` |
| `1057/1` | `hero.levelUp` (`hero.Up_LevelUp`) | C→S | `1057/1` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/1` | `hero.levelUp` (`hero.Dn_LevelUp`) | S→C | `1057/1` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/2` | `hero.knightExchange` (`hero.Up_KnightExchange`) | C→S | `1057/2` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/2` | `hero.knightExchange` (`hero.Dn_KnightExchange`) | S→C | `1057/2` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/3` | `hero.qualityUp` (`uint32`) | C→S | `1057/3` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/3` | `hero.qualityUp` (`hero.Dn_QualityUp`) | S→C | `1057/3` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/4` | `hero.exclusiveLevelUp` (`uint32`) | C→S | `1057/4` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/4` | `hero.exclusiveLevelUp` (`hero.Dn_SkillLevelUp`) | S→C | `1057/4` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/5` | `hero.masteryLevelUp` (`uint32`) | C→S | `1057/5` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/5` | `hero.masteryLevelUp` (`hero.Dn_SkillLevelUp`) | S→C | `1057/5` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/6` | `hero.awakeLevelUp` (`uint32`) | C→S | `1057/6` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/6` | `hero.awakeLevelUp` (`hero.Dn_SkillLevelUp`) | S→C | `1057/6` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/7` | `hero.wearSkin` (`hero.Up_WearSkin`) | C→S | `1057/7` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/7` | `hero.wearSkin` (`msg.Empty`) | S→C | `1057/7` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/8` | `hero.clickHeroAddTrust` (`uint32`) | C→S | `1057/8` | hero | DECODED | `cs/hero/hero.proto`; decoded: yes |
| `1057/8` | `hero.clickHeroAddTrust` (`msg.HeroTrust`) | S→C | `1057/8` | hero | DECODED | `cs/hero/hero.proto`; decoded: yes |
| `1057/9` | `hero.sendTrustGift` (`hero.Up_SendTrustGift`) | C→S | `1057/9` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/9` | `hero.sendTrustGift` (`msg.Cost`) | S→C | `1057/9` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/10` | `hero.recvOneKeyTrustReward` (`uint32`) | C→S | `1057/10` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/10` | `hero.recvOneKeyTrustReward` (`msg.Reward`) | S→C | `1057/10` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/11` | `hero.knightUp` (`msg.Empty`) | C→S | `1057/11` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/11` | `hero.knightUp` (`msg.CostReward`) | S→C | `1057/11` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/12` | `hero.epLevelUp` (`hero.Up_EpLevelUp`) | C→S | `1057/12` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/12` | `hero.epLevelUp` (`hero.Dn_EpLevelUp`) | S→C | `1057/12` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/13` | `hero.exclusiveLvSkip` (`uint32`) | C→S | `1057/13` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/13` | `hero.exclusiveLvSkip` (`hero.Dn_ExclusiveLvSkip`) | S→C | `1057/13` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/14` | `hero.heroSwap` (`hero.Up_HeroSwap`) | C→S | `1057/14` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/14` | `hero.heroSwap` (`hero.Dn_HeroSwap`) | S→C | `1057/14` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/15` | `hero.swapExclusiveMaterial` (`hero.Up_SwapExclusiveMaterial`) | C→S | `1057/15` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/15` | `hero.swapExclusiveMaterial` (`hero.Dn_SwapExclusiveMaterial`) | S→C | `1057/15` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/16` | `hero.allLevelUp` (`uint32`) | C→S | `1057/16` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/16` | `hero.allLevelUp` (`hero.Dn_AllLevelUp`) | S→C | `1057/16` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/17` | `hero.allEpLevelUp` (`uint32`) | C→S | `1057/17` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/17` | `hero.allEpLevelUp` (`hero.Dn_AllEpLevelUp`) | S→C | `1057/17` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/18` | `hero.exclusiveReset` (`hero.Up_ExclusiveReset`) | C→S | `1057/18` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/18` | `hero.exclusiveReset` (`hero.Dn_ExclusiveReset`) | S→C | `1057/18` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/19` | `hero.unlockGloryWing` (`uint32`) | C→S | `1057/19` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/19` | `hero.unlockGloryWing` (`msg.Hero`) | S→C | `1057/19` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/20` | `hero.setPinned` (`hero.Up_SetPinned`) | C→S | `1057/20` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1057/20` | `hero.setPinned` (`msg.Hero`) | S→C | `1057/20` | hero | SCHEMA | `cs/hero/hero.proto` |
| `1058/1` | `fairy.levelUp` (`uint32`) | C→S | `1058/1` | fairy | SCHEMA | `cs/fairy/fairy.proto` |
| `1058/1` | `fairy.levelUp` (`fairy.Dn_LevelUp`) | S→C | `1058/1` | fairy | SCHEMA | `cs/fairy/fairy.proto` |
| `1059/1` | `line_quest.submit` (`line_quest.Up_Submit`) | C→S | `1059/1` | line_quest | SCHEMA | `cs/line_quest/line_quest.proto` |
| `1059/1` | `line_quest.submit` (`msg.Reward`) | S→C | `1059/1` | line_quest | SCHEMA | `cs/line_quest/line_quest.proto` |
| `1059/2` | `line_quest.submitAll` (`line_quest.Up_SubmitAll`) | C→S | `1059/2` | line_quest | SCHEMA | `cs/line_quest/line_quest.proto` |
| `1059/2` | `line_quest.submitAll` (`msg.Reward`) | S→C | `1059/2` | line_quest | SCHEMA | `cs/line_quest/line_quest.proto` |
| `1060/1` | `dual_capture.saveAndUseSingle` (`msg.DualCaptureSingle`) | C→S | `1060/1` | dual_capture | SCHEMA | `cs/dual_capture/dual_capture.proto` |
| `1060/1` | `dual_capture.saveAndUseSingle` (`msg.Empty`) | S→C | `1060/1` | dual_capture | SCHEMA | `cs/dual_capture/dual_capture.proto` |
| `1060/2` | `dual_capture.saveAndUseDouble` (`msg.DualCaptureDoubleSet`) | C→S | `1060/2` | dual_capture | SCHEMA | `cs/dual_capture/dual_capture.proto` |
| `1060/2` | `dual_capture.saveAndUseDouble` (`msg.Empty`) | S→C | `1060/2` | dual_capture | SCHEMA | `cs/dual_capture/dual_capture.proto` |
| `1060/3` | `dual_capture.useDouble` (`uint32`) | C→S | `1060/3` | dual_capture | SCHEMA | `cs/dual_capture/dual_capture.proto` |
| `1060/3` | `dual_capture.useDouble` (`msg.Empty`) | S→C | `1060/3` | dual_capture | SCHEMA | `cs/dual_capture/dual_capture.proto` |
| `1060/4` | `dual_capture.saveDoubleName` (`dual_capture.Up_SaveDoubleName`) | C→S | `1060/4` | dual_capture | SCHEMA | `cs/dual_capture/dual_capture.proto` |
| `1060/4` | `dual_capture.saveDoubleName` (`msg.Empty`) | S→C | `1060/4` | dual_capture | SCHEMA | `cs/dual_capture/dual_capture.proto` |
| `1060/5` | `dual_capture.queryLikeInfo` (`msg.Empty`) | C→S | `1060/5` | dual_capture | SCHEMA | `cs/dual_capture/dual_capture.proto` |
| `1060/5` | `dual_capture.queryLikeInfo` (`dual_capture.Dn_QueryLikeInfo`) | S→C | `1060/5` | dual_capture | SCHEMA | `cs/dual_capture/dual_capture.proto` |
| `1061/1` | `manual.unlock` (`uint32`) | C→S | `1061/1` | manual | DECODED | `cs/manual/manual.proto`; decoded: yes |
| `1061/1` | `manual.unlock` (`msg.Empty`) | S→C | `1061/1` | manual | DECODED | `cs/manual/manual.proto`; decoded: yes |
| `1061/2` | `manual.recvReward` (`uint32`) | C→S | `1061/2` | manual | DECODED | `cs/manual/manual.proto`; decoded: yes |
| `1061/2` | `manual.recvReward` (`msg.Reward`) | S→C | `1061/2` | manual | DECODED | `cs/manual/manual.proto`; decoded: yes |
| `1062/1` | `expl.finishStep` (`msg.ExplStep`) | C→S | `1062/1` | expl | SCHEMA | `cs/expl/expl.proto` |
| `1062/1` | `expl.finishStep` (`cs_common.Dn_FinishStep`) | S→C | `1062/1` | expl | SCHEMA | `cs/expl/expl.proto` |
| `1062/2` | `expl.queryTaskChosenStat` (`uint32`) | C→S | `1062/2` | expl | SCHEMA | `cs/expl/expl.proto` |
| `1062/2` | `expl.queryTaskChosenStat` (`msg.ExplLineTaskChosenStat`) | S→C | `1062/2` | expl | SCHEMA | `cs/expl/expl.proto` |
| `1062/3` | `expl.resetExpl` (`uint32`) | C→S | `1062/3` | expl | SCHEMA | `cs/expl/expl.proto` |
| `1062/3` | `expl.resetExpl` (`msg.Empty`) | S→C | `1062/3` | expl | SCHEMA | `cs/expl/expl.proto` |
| `1062/4` | `expl.skipExpl` (`uint32`) | C→S | `1062/4` | expl | SCHEMA | `cs/expl/expl.proto` |
| `1062/4` | `expl.skipExpl` (`expl.Dn_SkipExpl`) | S→C | `1062/4` | expl | SCHEMA | `cs/expl/expl.proto` |
| `1063/1` | `regular.recvBoxReward` (`regular.Up_RecvBoxReward`) | C→S | `1063/1` | regular | DECODED | `cs/regular/regular.proto`; decoded: yes |
| `1063/1` | `regular.recvBoxReward` (`msg.Reward`) | S→C | `1063/1` | regular | DECODED | `cs/regular/regular.proto`; decoded: yes |
| `1064/1` | `dream_god.awake` (`msg.Empty`) | C→S | `1064/1` | dream_god | SCHEMA | `cs/dream_god/dream_god.proto` |
| `1064/1` | `dream_god.awake` (`dream_god.Dn_Awake`) | S→C | `1064/1` | dream_god | SCHEMA | `cs/dream_god/dream_god.proto` |
| `1064/2` | `dream_god.recvFreeBuff` (`msg.Empty`) | C→S | `1064/2` | dream_god | DECODED | `cs/dream_god/dream_god.proto`; decoded: yes |
| `1064/2` | `dream_god.recvFreeBuff` (`dream_god.Dn_Buff`) | S→C | `1064/2` | dream_god | DECODED | `cs/dream_god/dream_god.proto`; decoded: yes |
| `1064/3` | `dream_god.recvCondBuff` (`msg.Empty`) | C→S | `1064/3` | dream_god | SCHEMA | `cs/dream_god/dream_god.proto` |
| `1064/3` | `dream_god.recvCondBuff` (`dream_god.Dn_Buff`) | S→C | `1064/3` | dream_god | SCHEMA | `cs/dream_god/dream_god.proto` |
| `1065/1` | `guild_vs.openBossPanel` (`msg.Empty`) | C→S | `1065/1` | guild_vs | DECODED | `cs/guild_vs/guild_vs.proto`; decoded: yes |
| `1065/1` | `guild_vs.openBossPanel` (`guild_vs.Dn_OpenBossPanel`) | S→C | `1065/1` | guild_vs | DECODED | `cs/guild_vs/guild_vs.proto`; decoded: yes |
| `1065/2` | `guild_vs.exitBossPanel` (`msg.Empty`) | C→S | `1065/2` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/2` | `guild_vs.exitBossPanel` (`msg.Empty`) | S→C | `1065/2` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/3` | `guild_vs.autoBattle` (`guild_vs.Up_AutoBattle`) | C→S | `1065/3` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/3` | `guild_vs.autoBattle` (`guild_vs.Dn_AutoBattle`) | S→C | `1065/3` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/4` | `guild_vs.openQuestPanel` (`msg.Empty`) | C→S | `1065/4` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/4` | `guild_vs.openQuestPanel` (`guild_vs.Dn_OpenQuestPanel`) | S→C | `1065/4` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/5` | `guild_vs.openReportPanel` (`msg.Empty`) | C→S | `1065/5` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/5` | `guild_vs.openReportPanel` (`guild_vs.Dn_OpenReportPanel`) | S→C | `1065/5` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/6` | `guild_vs.setPioneer` (`guild_vs.Up_SetPioneer`) | C→S | `1065/6` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/6` | `guild_vs.setPioneer` (`msg.Empty`) | S→C | `1065/6` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/7` | `guild_vs.openPioneerPanel` (`msg.Empty`) | C→S | `1065/7` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/7` | `guild_vs.openPioneerPanel` (`guild_vs.Dn_OpenPioneerPanel`) | S→C | `1065/7` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/8` | `guild_vs.setTeams` (`guild_vs.Up_SetTeams`) | C→S | `1065/8` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/8` | `guild_vs.setTeams` (`msg.Empty`) | S→C | `1065/8` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/9` | `guild_vs.openFinalReport` (`msg.Empty`) | C→S | `1065/9` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/9` | `guild_vs.openFinalReport` (`guild_vs.Dn_OpenFinalReport`) | S→C | `1065/9` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/10` | `guild_vs.recvReward` (`msg.Empty`) | C→S | `1065/10` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/10` | `guild_vs.recvReward` (`guild_vs.Dn_RecvReward`) | S→C | `1065/10` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `1065/11` | `guild_vs.openDailyContribPanel` (`msg.Empty`) | C→S | `1065/11` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` (hot update 1463096 only) |
| `1065/11` | `guild_vs.openDailyContribPanel` (`guild_vs.Dn_OpenDailyContribPanel`) | S→C | `1065/11` | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` (hot update 1463096 only) |
| `1066/1` | `delicious_cooking.cookCuisine` (`delicious_cooking.Up_CookCuisine`) | C→S | `1066/1` | delicious_cooking | SCHEMA | `cs/delicious_cooking/delicious_cooking.proto` |
| `1066/1` | `delicious_cooking.cookCuisine` (`delicious_cooking.Dn_CookCuisine`) | S→C | `1066/1` | delicious_cooking | SCHEMA | `cs/delicious_cooking/delicious_cooking.proto` |
| `1067/1` | `academy_world.openGuildPanel` (`msg.Empty`) | C→S | `1067/1` | academy_world | DECODED | `cs/academy_world/academy_world.proto`; decoded: yes |
| `1067/1` | `academy_world.openGuildPanel` (`academy_world.Dn_OpenGuildPanel`) | S→C | `1067/1` | academy_world | DECODED | `cs/academy_world/academy_world.proto`; decoded: yes |
| `1067/2` | `academy_world.voteTimeSlot` (`uint32`) | C→S | `1067/2` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/2` | `academy_world.voteTimeSlot` (`academy_world.Dn_VoteTimeSlot`) | S→C | `1067/2` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/3` | `academy_world.setTeams` (`academy_world.Up_SetTeams`) | C→S | `1067/3` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/3` | `academy_world.setTeams` (`msg.Empty`) | S→C | `1067/3` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/4` | `academy_world.help` (`int64`) | C→S | `1067/4` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/4` | `academy_world.help` (`academy_world.Dn_Help`) | S→C | `1067/4` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/5` | `academy_world.openWorldPanel` (`msg.Empty`) | C→S | `1067/5` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/5` | `academy_world.openWorldPanel` (`academy_world.Dn_OpenWorldPanel`) | S→C | `1067/5` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/6` | `academy_world.openCrystalPanel` (`uint32`) | C→S | `1067/6` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/6` | `academy_world.openCrystalPanel` (`academy_world.Dn_OpenCrystalPanel`) | S→C | `1067/6` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/7` | `academy_world.crystalGuard` (`academy_world.Up_CrystalGuard`) | C→S | `1067/7` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/7` | `academy_world.crystalGuard` (`academy_world.Dn_CrystalGuard`) | S→C | `1067/7` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/8` | `academy_world.crystalPlunder` (`academy_world.Up_CrystalPlunder`) | C→S | `1067/8` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/8` | `academy_world.crystalPlunder` (`academy_world.Dn_CrystalPlunder`) | S→C | `1067/8` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/9` | `academy_world.crystalRecord` (`msg.Empty`) | C→S | `1067/9` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/9` | `academy_world.crystalRecord` (`academy_world.Dn_CrystalRecord`) | S→C | `1067/9` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/10` | `academy_world.worldRecord` (`msg.Empty`) | C→S | `1067/10` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/10` | `academy_world.worldRecord` (`academy_world.Dn_WorldRecord`) | S→C | `1067/10` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/11` | `academy_world.btRecord` (`msg.Empty`) | C→S | `1067/11` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/11` | `academy_world.btRecord` (`academy_world.Dn_BtRecord`) | S→C | `1067/11` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/12` | `academy_world.weeklySettleRecord` (`msg.Empty`) | C→S | `1067/12` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/12` | `academy_world.weeklySettleRecord` (`academy_world.Dn_WeeklySettleRecord`) | S→C | `1067/12` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/13` | `academy_world.spanSettleRecord` (`msg.Empty`) | C→S | `1067/13` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/13` | `academy_world.spanSettleRecord` (`academy_world.Dn_SpanSettleRecord`) | S→C | `1067/13` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/14` | `academy_world.favoriteBtRecord` (`academy_world.Up_FavoriteBtRecord`) | C→S | `1067/14` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/14` | `academy_world.favoriteBtRecord` (`msg.Empty`) | S→C | `1067/14` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/15` | `academy_world.unfavoriteBtRecord` (`academy_world.Up_UnfavoriteBtRecord`) | C→S | `1067/15` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/15` | `academy_world.unfavoriteBtRecord` (`msg.Empty`) | S→C | `1067/15` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/16` | `academy_world.honorRecord` (`int64`) | C→S | `1067/16` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/16` | `academy_world.honorRecord` (`academy_world.Dn_HonorRecord`) | S→C | `1067/16` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/17` | `academy_world.cupRecord` (`academy_world.Up_CupRecord`) | C→S | `1067/17` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/17` | `academy_world.cupRecord` (`academy_world.Dn_CupRecord`) | S→C | `1067/17` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/21` | `academy_world.setTimeSlot` (`uint32`) | C→S | `1067/21` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/21` | `academy_world.setTimeSlot` (`msg.Empty`) | S→C | `1067/21` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/22` | `academy_world.setSquads` (`academy_world.Up_SetSquads`) | C→S | `1067/22` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/22` | `academy_world.setSquads` (`academy_world.Dn_SetSquads`) | S→C | `1067/22` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/23` | `academy_world.declareWar` (`academy_world.Up_DeclareWar`) | C→S | `1067/23` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/23` | `academy_world.declareWar` (`academy_world.Dn_DeclareWar`) | S→C | `1067/23` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/24` | `academy_world.cancelWar` (`uint32`) | C→S | `1067/24` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/24` | `academy_world.cancelWar` (`academy_world.Dn_CancelWar`) | S→C | `1067/24` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/25` | `academy_world.replaceWarSquad` (`academy_world.Up_ReplaceWarSquad`) | C→S | `1067/25` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/25` | `academy_world.replaceWarSquad` (`academy_world.Dn_ReplaceWarSquad`) | S→C | `1067/25` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/26` | `academy_world.setGarrison` (`academy_world.Up_SetGarrison`) | C→S | `1067/26` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/26` | `academy_world.setGarrison` (`academy_world.Dn_SetGarrison`) | S→C | `1067/26` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/27` | `academy_world.setAbandonPriority` (`academy_world.Up_SetAbandonPriority`) | C→S | `1067/27` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/27` | `academy_world.setAbandonPriority` (`msg.Empty`) | S→C | `1067/27` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/28` | `academy_world.cancelGarrison` (`uint32`) | C→S | `1067/28` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/28` | `academy_world.cancelGarrison` (`academy_world.Dn_CancelGarrison`) | S→C | `1067/28` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/29` | `academy_world.replaceGarrisonSquad` (`academy_world.Up_ReplaceGarrisonSquad`) | C→S | `1067/29` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1067/29` | `academy_world.replaceGarrisonSquad` (`academy_world.Dn_ReplaceGarrisonSquad`) | S→C | `1067/29` | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `1068/1` | `team_battle.ready` (`bool`) | C→S | `1068/1` | team_battle | SCHEMA | `cs/team_battle/team_battle.proto` |
| `1068/1` | `team_battle.ready` (`msg.Empty`) | S→C | `1068/1` | team_battle | SCHEMA | `cs/team_battle/team_battle.proto` |
| `1068/2` | `team_battle.setFairy` (`uint32`) | C→S | `1068/2` | team_battle | SCHEMA | `cs/team_battle/team_battle.proto` |
| `1068/2` | `team_battle.setFairy` (`msg.Empty`) | S→C | `1068/2` | team_battle | SCHEMA | `cs/team_battle/team_battle.proto` |
| `1068/3` | `team_battle.setSlot` (`msg.SlotUnit`) | C→S | `1068/3` | team_battle | SCHEMA | `cs/team_battle/team_battle.proto` |
| `1068/3` | `team_battle.setSlot` (`msg.Empty`) | S→C | `1068/3` | team_battle | SCHEMA | `cs/team_battle/team_battle.proto` |
| `1068/4` | `team_battle.reconnect` (`msg.Empty`) | C→S | `1068/4` | team_battle | SCHEMA | `cs/team_battle/team_battle.proto` |
| `1068/4` | `team_battle.reconnect` (`team_battle.Dn_Reconnect`) | S→C | `1068/4` | team_battle | SCHEMA | `cs/team_battle/team_battle.proto` |
| `1069/1` | `idle_arena.openPanel` (`msg.Empty`) | C→S | `1069/1` | idle_arena | SCHEMA | `cs/idle_arena/idle_arena.proto` |
| `1069/1` | `idle_arena.openPanel` (`idle_arena.Dn_OpenPanel`) | S→C | `1069/1` | idle_arena | SCHEMA | `cs/idle_arena/idle_arena.proto` |
| `1069/2` | `idle_arena.welcome` (`msg.Empty`) | C→S | `1069/2` | idle_arena | SCHEMA | `cs/idle_arena/idle_arena.proto` |
| `1069/2` | `idle_arena.welcome` (`idle_arena.Dn_Welcome`) | S→C | `1069/2` | idle_arena | SCHEMA | `cs/idle_arena/idle_arena.proto` |
| `1069/3` | `idle_arena.dailyReport` (`msg.Empty`) | C→S | `1069/3` | idle_arena | SCHEMA | `cs/idle_arena/idle_arena.proto` |
| `1069/3` | `idle_arena.dailyReport` (`idle_arena.Dn_DailyReport`) | S→C | `1069/3` | idle_arena | SCHEMA | `cs/idle_arena/idle_arena.proto` |
| `1069/4` | `idle_arena.queryHeroStats` (`uint32`) | C→S | `1069/4` | idle_arena | SCHEMA | `cs/idle_arena/idle_arena.proto` |
| `1069/4` | `idle_arena.queryHeroStats` (`idle_arena.Dn_QueryHeroStats`) | S→C | `1069/4` | idle_arena | SCHEMA | `cs/idle_arena/idle_arena.proto` |
| `1069/5` | `idle_arena.queryRecords` (`idle_arena.Up_QueryRecords`) | C→S | `1069/5` | idle_arena | SCHEMA | `cs/idle_arena/idle_arena.proto` |
| `1069/5` | `idle_arena.queryRecords` (`idle_arena.Dn_QueryRecords`) | S→C | `1069/5` | idle_arena | SCHEMA | `cs/idle_arena/idle_arena.proto` |
| `1069/6` | `idle_arena.setFormation` (`idle_arena.Up_SetFormation`) | C→S | `1069/6` | idle_arena | SCHEMA | `cs/idle_arena/idle_arena.proto` |
| `1069/6` | `idle_arena.setFormation` (`msg.Empty`) | S→C | `1069/6` | idle_arena | SCHEMA | `cs/idle_arena/idle_arena.proto` |
| `1070/2` | `zone_group.recvExplReward` (`zone_group.Up_RecvExplReward`) | C→S | `1070/2` | zone_group | SCHEMA | `cs/zone_group/zone_group.proto` |
| `1070/2` | `zone_group.recvExplReward` (`msg.Reward`) | S→C | `1070/2` | zone_group | SCHEMA | `cs/zone_group/zone_group.proto` |
| `1070/3` | `zone_group.recvZoneReward` (`zone_group.Up_RecvZoneReward`) | C→S | `1070/3` | zone_group | SCHEMA | `cs/zone_group/zone_group.proto` |
| `1070/3` | `zone_group.recvZoneReward` (`msg.Reward`) | S→C | `1070/3` | zone_group | SCHEMA | `cs/zone_group/zone_group.proto` |
| `1070/4` | `zone_group.queryFriendsMaxZone` (`msg.Empty`) | C→S | `1070/4` | zone_group | SCHEMA | `cs/zone_group/zone_group.proto` |
| `1070/4` | `zone_group.queryFriendsMaxZone` (`zone_group.Dn_QueryFriendsMaxZone`) | S→C | `1070/4` | zone_group | SCHEMA | `cs/zone_group/zone_group.proto` |
| `1071/1` | `charge.chargeByVoucher` (`charge.Up_ChargeByVoucher`) | C→S | `1071/1` | charge | SCHEMA | `cs/charge/charge.proto` |
| `1071/1` | `charge.chargeByVoucher` (`msg.Cost`) | S→C | `1071/1` | charge | SCHEMA | `cs/charge/charge.proto` |
| `1072/1` | `gachapon.openPanel` (`uint32`) | C→S | `1072/1` | gachapon | SCHEMA | `cs/gachapon/gachapon.proto` |
| `1072/1` | `gachapon.openPanel` (`gachapon.Dn_Gachapon`) | S→C | `1072/1` | gachapon | SCHEMA | `cs/gachapon/gachapon.proto` |
| `1072/2` | `gachapon.draw` (`uint32`) | C→S | `1072/2` | gachapon | SCHEMA | `cs/gachapon/gachapon.proto` |
| `1072/2` | `gachapon.draw` (`gachapon.Dn_Draw`) | S→C | `1072/2` | gachapon | SCHEMA | `cs/gachapon/gachapon.proto` |
| `1073/1` | `lraid.move` (`cs_mapx.Up_Move`) | C→S | `1073/1` | lraid | DECODED | `cs/lraid/lraid.proto`; decoded: yes |
| `1073/1` | `lraid.move` (`cs_mapx.Dn_Move`) | S→C | `1073/1` | lraid | DECODED | `cs/lraid/lraid.proto`; decoded: yes |
| `1073/2` | `lraid.recvTreasure` (`cs_mapx.Up_RecvTreasure`) | C→S | `1073/2` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/2` | `lraid.recvTreasure` (`cs_mapx.Dn_RecvTreasure`) | S→C | `1073/2` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/3` | `lraid.bpClickObj` (`cs_mapx.Up_BpClickObj`) | C→S | `1073/3` | lraid | DECODED | `cs/lraid/lraid.proto`; decoded: yes |
| `1073/3` | `lraid.bpClickObj` (`cs_mapx.Dn_BpClickObj`) | S→C | `1073/3` | lraid | DECODED | `cs/lraid/lraid.proto`; decoded: yes |
| `1073/4` | `lraid.startWildMonsterBattle` (`cs_mapx.Up_StartWildMonsterBattle`) | C→S | `1073/4` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/4` | `lraid.startWildMonsterBattle` (`cs_mapx.Dn_StartWildMonsterBattle`) | S→C | `1073/4` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/5` | `lraid.endWildMonsterBattle` (`cs_mapx.Up_EndWildMonsterBattle`) | C→S | `1073/5` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/5` | `lraid.endWildMonsterBattle` (`cs_mapx.Dn_EndWildMonsterBattle`) | S→C | `1073/5` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/6` | `lraid.moveObject` (`cs_mapx.Up_MoveObject`) | C→S | `1073/6` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/6` | `lraid.moveObject` (`msg.Empty`) | S→C | `1073/6` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/7` | `lraid.stroke` (`cs_mapx.Up_Stroke`) | C→S | `1073/7` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/7` | `lraid.stroke` (`msg.Empty`) | S→C | `1073/7` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/8` | `lraid.enter` (`cs_mapx.Up_Enter`) | C→S | `1073/8` | lraid | DECODED | `cs/lraid/lraid.proto`; decoded: yes |
| `1073/8` | `lraid.enter` (`msg.Empty`) | S→C | `1073/8` | lraid | DECODED | `cs/lraid/lraid.proto`; decoded: yes |
| `1073/9` | `lraid.exit` (`cs_mapx.Up_Exit`) | C→S | `1073/9` | lraid | DECODED | `cs/lraid/lraid.proto`; decoded: yes |
| `1073/9` | `lraid.exit` (`cs_mapx.Dn_Exit`) | S→C | `1073/9` | lraid | DECODED | `cs/lraid/lraid.proto`; decoded: yes |
| `1073/10` | `lraid.unlockSpecFog` (`cs_mapx.Up_UnlockSpecFog`) | C→S | `1073/10` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/10` | `lraid.unlockSpecFog` (`msg.Empty`) | S→C | `1073/10` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/11` | `lraid.moveInRange` (`cs_mapx.Up_MoveInRange`) | C→S | `1073/11` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/11` | `lraid.moveInRange` (`msg.Empty`) | S→C | `1073/11` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/12` | `lraid.moveInBpRange` (`cs_mapx.Up_MoveInBpRange`) | C→S | `1073/12` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/12` | `lraid.moveInBpRange` (`cs_mapx.Dn_MoveInBpRange`) | S→C | `1073/12` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/13` | `lraid.moveOutBpRange` (`cs_mapx.Up_MoveOutBpRange`) | C→S | `1073/13` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/13` | `lraid.moveOutBpRange` (`cs_mapx.Dn_MoveOutBpRange`) | S→C | `1073/13` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/14` | `lraid.overwhelmWildMonster` (`cs_mapx.Up_OverwhelmWildMonster`) | C→S | `1073/14` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/14` | `lraid.overwhelmWildMonster` (`cs_mapx.Dn_OverwhelmWildMonster`) | S→C | `1073/14` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/15` | `lraid.finishRace` (`cs_mapx.Up_FinishRace`) | C→S | `1073/15` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/15` | `lraid.finishRace` (`cs_mapx.Dn_FinishRace`) | S→C | `1073/15` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/16` | `lraid.dramaMonsterStartBattle` (`cs_mapx.Up_StartDramaMonsterBattle`) | C→S | `1073/16` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/16` | `lraid.dramaMonsterStartBattle` (`cs_mapx.Dn_StartDramaMonsterBattle`) | S→C | `1073/16` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/17` | `lraid.dramaMonsterEndBattle` (`cs_mapx.Up_EndDramaMonsterBattle`) | C→S | `1073/17` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/17` | `lraid.dramaMonsterEndBattle` (`cs_mapx.Dn_EndDramaMonsterBattle`) | S→C | `1073/17` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/18` | `lraid.bpReset` (`cs_mapx.Up_BpReset`) | C→S | `1073/18` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/18` | `lraid.bpReset` (`cs_mapx.Dn_BpReset`) | S→C | `1073/18` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/19` | `lraid.addMapBuff` (`cs_mapx.Up_AddMapBuff`) | C→S | `1073/19` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/19` | `lraid.addMapBuff` (`msg.Empty`) | S→C | `1073/19` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/20` | `lraid.startDynWildMonsterBattle` (`cs_mapx.Up_StartDynWildMonsterBattle`) | C→S | `1073/20` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/20` | `lraid.startDynWildMonsterBattle` (`cs_mapx.Dn_StartDynWildMonsterBattle`) | S→C | `1073/20` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/21` | `lraid.endDynWildMonsterBattle` (`cs_mapx.Up_EndDynWildMonsterBattle`) | C→S | `1073/21` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/21` | `lraid.endDynWildMonsterBattle` (`cs_mapx.Dn_EndDynWildMonsterBattle`) | S→C | `1073/21` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/22` | `lraid.recvDynTreasure` (`cs_mapx.Up_RecvDynTreasure`) | C→S | `1073/22` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/22` | `lraid.recvDynTreasure` (`cs_mapx.Dn_RecvDynTreasure`) | S→C | `1073/22` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/23` | `lraid.transport` (`cs_mapx.Up_Transport`) | C→S | `1073/23` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/23` | `lraid.transport` (`msg.MapLocx`) | S→C | `1073/23` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/24` | `lraid.activateTransport` (`cs_mapx.Up_ActivateTransport`) | C→S | `1073/24` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/24` | `lraid.activateTransport` (`cs_mapx.Dn_ActivateTransport`) | S→C | `1073/24` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/25` | `lraid.startNpcBattle` (`cs_mapx.Up_StartNpcBattle`) | C→S | `1073/25` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/25` | `lraid.startNpcBattle` (`cs_mapx.Dn_StartNpcBattle`) | S→C | `1073/25` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/26` | `lraid.endNpcBattle` (`cs_mapx.Up_EndNpcBattle`) | C→S | `1073/26` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/26` | `lraid.endNpcBattle` (`cs_mapx.Dn_EndNpcBattle`) | S→C | `1073/26` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/27` | `lraid.jumpToLoc` (`cs_mapx.Up_JumpToLoc`) | C→S | `1073/27` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/27` | `lraid.jumpToLoc` (`msg.Empty`) | S→C | `1073/27` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/28` | `lraid.delMapBuff` (`cs_mapx.Up_DelMapBuff`) | C→S | `1073/28` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/28` | `lraid.delMapBuff` (`msg.Empty`) | S→C | `1073/28` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/29` | `lraid.backMap` (`cs_mapx.Up_BackMap`) | C→S | `1073/29` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/29` | `lraid.backMap` (`msg.MapLocx`) | S→C | `1073/29` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/30` | `lraid.detectObject` (`cs_mapx.Up_DetectObject`) | C→S | `1073/30` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1073/30` | `lraid.detectObject` (`cs_mapx.Dn_DetectObject`) | S→C | `1073/30` | lraid | SCHEMA | `cs/lraid/lraid.proto` |
| `1074/1` | `guide.addTutorials` (`guide.Up_AddTutorials`) | C→S | `1074/1` | guide | DECODED | `cs/guide/guide.proto`; decoded: yes |
| `1074/1` | `guide.addTutorials` (`msg.Empty`) | S→C | `1074/1` | guide | DECODED | `cs/guide/guide.proto`; decoded: yes |
| `1074/2` | `guide.addMechanic` (`uint32`) | C→S | `1074/2` | guide | SCHEMA | `cs/guide/guide.proto` |
| `1074/2` | `guide.addMechanic` (`msg.Empty`) | S→C | `1074/2` | guide | SCHEMA | `cs/guide/guide.proto` |
| `1074/3` | `guide.addUnitLabelTypes` (`guide.Up_AddUnitLabelTypes`) | C→S | `1074/3` | guide | SCHEMA | `cs/guide/guide.proto` |
| `1074/3` | `guide.addUnitLabelTypes` (`msg.Empty`) | S→C | `1074/3` | guide | SCHEMA | `cs/guide/guide.proto` |
| `1074/4` | `guide.addUnitHubPresetID` (`guide.Up_AddUnitHubPresetID`) | C→S | `1074/4` | guide | SCHEMA | `cs/guide/guide.proto` |
| `1074/4` | `guide.addUnitHubPresetID` (`msg.Empty`) | S→C | `1074/4` | guide | SCHEMA | `cs/guide/guide.proto` |
| `1074/5` | `guide.addPlotDisplay` (`uint32`) | C→S | `1074/5` | guide | SCHEMA | `cs/guide/guide.proto` |
| `1074/5` | `guide.addPlotDisplay` (`msg.Empty`) | S→C | `1074/5` | guide | SCHEMA | `cs/guide/guide.proto` |
| `1074/6` | `guide.addPlotChoice` (`guide.Up_AddPlotChoice`) | C→S | `1074/6` | guide | SCHEMA | `cs/guide/guide.proto` |
| `1074/6` | `guide.addPlotChoice` (`msg.Empty`) | S→C | `1074/6` | guide | SCHEMA | `cs/guide/guide.proto` |
| `1074/7` | `guide.queryPlotChoiceIdx` (`uint32`) | C→S | `1074/7` | guide | SCHEMA | `cs/guide/guide.proto` |
| `1074/7` | `guide.queryPlotChoiceIdx` (`guide.Dn_QueryPlotChoiceIdx`) | S→C | `1074/7` | guide | SCHEMA | `cs/guide/guide.proto` |
| `1075/1` | `spring_fish.startFishing` (`spring_fish.Up_StartFishing`) | C→S | `1075/1` | spring_fish | SCHEMA | `cs/spring_fish/spring_fish.proto` |
| `1075/1` | `spring_fish.startFishing` (`spring_fish.Dn_StartFishing`) | S→C | `1075/1` | spring_fish | SCHEMA | `cs/spring_fish/spring_fish.proto` |
| `1075/2` | `spring_fish.catchFish` (`msg.Empty`) | C→S | `1075/2` | spring_fish | SCHEMA | `cs/spring_fish/spring_fish.proto` |
| `1075/2` | `spring_fish.catchFish` (`spring_fish.Dn_CatchFish`) | S→C | `1075/2` | spring_fish | SCHEMA | `cs/spring_fish/spring_fish.proto` |
| `1075/3` | `spring_fish.useItem` (`spring_fish.Up_UseItem`) | C→S | `1075/3` | spring_fish | SCHEMA | `cs/spring_fish/spring_fish.proto` |
| `1075/3` | `spring_fish.useItem` (`msg.Cost`) | S→C | `1075/3` | spring_fish | SCHEMA | `cs/spring_fish/spring_fish.proto` |
| `1075/4` | `spring_fish.queryWaveSlot` (`uint32`) | C→S | `1075/4` | spring_fish | SCHEMA | `cs/spring_fish/spring_fish.proto` |
| `1075/4` | `spring_fish.queryWaveSlot` (`spring_fish.Dn_QueryWaveSlot`) | S→C | `1075/4` | spring_fish | SCHEMA | `cs/spring_fish/spring_fish.proto` |
| `1075/5` | `spring_fish.queryUserSlot` (`int64`) | C→S | `1075/5` | spring_fish | SCHEMA | `cs/spring_fish/spring_fish.proto` |
| `1075/5` | `spring_fish.queryUserSlot` (`cs_common.Dn_PushHSSpringFish`) | S→C | `1075/5` | spring_fish | SCHEMA | `cs/spring_fish/spring_fish.proto` |
| `1076/1` | `gallery.queryHero` (`msg.Empty`) | C→S | `1076/1` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/1` | `gallery.queryHero` (`gallery.Dn_Gallery`) | S→C | `1076/1` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/2` | `gallery.queryMonster` (`msg.Empty`) | C→S | `1076/2` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/2` | `gallery.queryMonster` (`gallery.Dn_Gallery`) | S→C | `1076/2` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/3` | `gallery.queryMechanic` (`msg.Empty`) | C→S | `1076/3` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/3` | `gallery.queryMechanic` (`gallery.Dn_Gallery`) | S→C | `1076/3` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/4` | `gallery.addArchivesID` (`uint32`) | C→S | `1076/4` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/4` | `gallery.addArchivesID` (`msg.Empty`) | S→C | `1076/4` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/5` | `gallery.queryArchives` (`msg.Empty`) | C→S | `1076/5` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/5` | `gallery.queryArchives` (`gallery.Dn_Gallery`) | S→C | `1076/5` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/6` | `gallery.queryItem` (`msg.Empty`) | C→S | `1076/6` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/6` | `gallery.queryItem` (`gallery.Dn_Gallery`) | S→C | `1076/6` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/7` | `gallery.queryDecoration` (`msg.Empty`) | C→S | `1076/7` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/7` | `gallery.queryDecoration` (`gallery.Dn_QueryDecoration`) | S→C | `1076/7` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/8` | `gallery.recvDecorationSuitReward` (`uint32`) | C→S | `1076/8` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/8` | `gallery.recvDecorationSuitReward` (`msg.Reward`) | S→C | `1076/8` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/9` | `gallery.queryClue` (`msg.Empty`) | C→S | `1076/9` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/9` | `gallery.queryClue` (`gallery.Dn_QueryClue`) | S→C | `1076/9` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/10` | `gallery.recvAllDecorationCntReward` (`msg.Empty`) | C→S | `1076/10` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1076/10` | `gallery.recvAllDecorationCntReward` (`msg.Reward`) | S→C | `1076/10` | gallery | SCHEMA | `cs/gallery/gallery.proto` |
| `1077/1` | `spell_matrix.openMarket` (`msg.Empty`) | C→S | `1077/1` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/1` | `spell_matrix.openMarket` (`spell_matrix.Dn_OpenMarket`) | S→C | `1077/1` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/2` | `spell_matrix.stockSpellBook` (`spell_matrix.Up_StockSpellBook`) | C→S | `1077/2` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/2` | `spell_matrix.stockSpellBook` (`spell_matrix.Dn_StockSpellBook`) | S→C | `1077/2` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/3` | `spell_matrix.recvIdleReward` (`msg.Empty`) | C→S | `1077/3` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/3` | `spell_matrix.recvIdleReward` (`spell_matrix.Dn_RecvIdleReward`) | S→C | `1077/3` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/4` | `spell_matrix.upgradeMarket` (`uint32`) | C→S | `1077/4` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/4` | `spell_matrix.upgradeMarket` (`spell_matrix.Dn_UpgradeMarket`) | S→C | `1077/4` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/5` | `spell_matrix.queryFavoriteHSFormula` (`msg.Empty`) | C→S | `1077/5` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/5` | `spell_matrix.queryFavoriteHSFormula` (`spell_matrix.Dn_QueryFavoriteHSFormula`) | S→C | `1077/5` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/6` | `spell_matrix.addFavoriteHSFormula` (`uint32`) | C→S | `1077/6` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/6` | `spell_matrix.addFavoriteHSFormula` (`msg.Empty`) | S→C | `1077/6` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/7` | `spell_matrix.delFavoriteHSFormula` (`uint32`) | C→S | `1077/7` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/7` | `spell_matrix.delFavoriteHSFormula` (`msg.Empty`) | S→C | `1077/7` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/10` | `spell_matrix.query` (`msg.Empty`) | C→S | `1077/10` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/10` | `spell_matrix.query` (`spell_matrix.Dn_Query`) | S→C | `1077/10` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/11` | `spell_matrix.build` (`spell_matrix.Up_Build`) | C→S | `1077/11` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/11` | `spell_matrix.build` (`spell_matrix.Dn_Build`) | S→C | `1077/11` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/12` | `spell_matrix.use` (`spell_matrix.Up_Use`) | C→S | `1077/12` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/12` | `spell_matrix.use` (`spell_matrix.Dn_Use`) | S→C | `1077/12` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/13` | `spell_matrix.end` (`uint32`) | C→S | `1077/13` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1077/13` | `spell_matrix.end` (`spell_matrix.Dn_End`) | S→C | `1077/13` | spell_matrix | SCHEMA | `cs/spell_matrix/spell_matrix.proto` |
| `1078/1` | `fight_pit.queryOppo` (`uint32`) | C→S | `1078/1` | fight_pit | SCHEMA | `cs/fight_pit/fight_pit.proto` |
| `1078/1` | `fight_pit.queryOppo` (`fight_pit.Dn_QueryOppo`) | S→C | `1078/1` | fight_pit | SCHEMA | `cs/fight_pit/fight_pit.proto` |
| `1078/2` | `fight_pit.autoBattle` (`cs_common.Up_AutoBattle`) | C→S | `1078/2` | fight_pit | SCHEMA | `cs/fight_pit/fight_pit.proto` |
| `1078/2` | `fight_pit.autoBattle` (`fight_pit.Dn_AutoBattle`) | S→C | `1078/2` | fight_pit | SCHEMA | `cs/fight_pit/fight_pit.proto` |
| `1078/3` | `fight_pit.confirmBattle` (`uint32`) | C→S | `1078/3` | fight_pit | SCHEMA | `cs/fight_pit/fight_pit.proto` |
| `1078/3` | `fight_pit.confirmBattle` (`fight_pit.Dn_ConfirmBattle`) | S→C | `1078/3` | fight_pit | SCHEMA | `cs/fight_pit/fight_pit.proto` |
| `1078/4` | `fight_pit.queryRecords` (`msg.Empty`) | C→S | `1078/4` | fight_pit | SCHEMA | `cs/fight_pit/fight_pit.proto` |
| `1078/4` | `fight_pit.queryRecords` (`fight_pit.Dn_QueryRecords`) | S→C | `1078/4` | fight_pit | SCHEMA | `cs/fight_pit/fight_pit.proto` |
| `1078/5` | `fight_pit.betOpenPanel` (`msg.Empty`) | C→S | `1078/5` | fight_pit | SCHEMA | `cs/fight_pit/fight_pit.proto` |
| `1078/5` | `fight_pit.betOpenPanel` (`fight_pit.Dn_BetOpenPanel`) | S→C | `1078/5` | fight_pit | SCHEMA | `cs/fight_pit/fight_pit.proto` |
| `1078/6` | `fight_pit.betPlace` (`fight_pit.Up_BetPlace`) | C→S | `1078/6` | fight_pit | SCHEMA | `cs/fight_pit/fight_pit.proto` |
| `1078/6` | `fight_pit.betPlace` (`msg.Empty`) | S→C | `1078/6` | fight_pit | SCHEMA | `cs/fight_pit/fight_pit.proto` |
| `1079/1` | `graid.enter` (`msg.Empty`) | C→S | `1079/1` | graid | DECODED | `cs/graid/graid.proto`; decoded: yes |
| `1079/1` | `graid.enter` (`graid.Dn_GRaid`) | S→C | `1079/1` | graid | DECODED | `cs/graid/graid.proto`; decoded: yes |
| `1079/2` | `graid.exit` (`msg.Empty`) | C→S | `1079/2` | graid | DECODED | `cs/graid/graid.proto`; decoded: yes |
| `1079/2` | `graid.exit` (`msg.Empty`) | S→C | `1079/2` | graid | DECODED | `cs/graid/graid.proto`; decoded: yes |
| `1079/3` | `graid.chooseBase` (`uint32`) | C→S | `1079/3` | graid | DECODED | `cs/graid/graid.proto`; decoded: yes |
| `1079/3` | `graid.chooseBase` (`graid.Dn_ChooseBase`) | S→C | `1079/3` | graid | DECODED | `cs/graid/graid.proto`; decoded: yes |
| `1079/4` | `graid.openPathPanel` (`uint32`) | C→S | `1079/4` | graid | SCHEMA | `cs/graid/graid.proto` |
| `1079/4` | `graid.openPathPanel` (`graid.Dn_OpenPathPanel`) | S→C | `1079/4` | graid | SCHEMA | `cs/graid/graid.proto` |
| `1079/5` | `graid.startPathBattle` (`graid.Up_StartPathBattle`) | C→S | `1079/5` | graid | SCHEMA | `cs/graid/graid.proto` |
| `1079/5` | `graid.startPathBattle` (`graid.Dn_StartPathBattle`) | S→C | `1079/5` | graid | SCHEMA | `cs/graid/graid.proto` |
| `1079/6` | `graid.endPathBattle` (`graid.Up_EndPathBattle`) | C→S | `1079/6` | graid | SCHEMA | `cs/graid/graid.proto` |
| `1079/6` | `graid.endPathBattle` (`graid.Dn_EndPathBattle`) | S→C | `1079/6` | graid | SCHEMA | `cs/graid/graid.proto` |
| `1079/7` | `graid.startAreaAutoBattle` (`graid.Up_StartAreaAutoBattle`) | C→S | `1079/7` | graid | DECODED | `cs/graid/graid.proto`; decoded: yes |
| `1079/7` | `graid.startAreaAutoBattle` (`graid.Dn_StartAreaAutoBattle`) | S→C | `1079/7` | graid | DECODED | `cs/graid/graid.proto`; decoded: yes |
| `1079/8` | `graid.chooseAreaBuff` (`graid.Up_ChooseAreaBuff`) | C→S | `1079/8` | graid | SCHEMA | `cs/graid/graid.proto` |
| `1079/8` | `graid.chooseAreaBuff` (`msg.Empty`) | S→C | `1079/8` | graid | SCHEMA | `cs/graid/graid.proto` |
| `1079/9` | `graid.openGacha` (`graid.Up_OpenGacha`) | C→S | `1079/9` | graid | SCHEMA | `cs/graid/graid.proto` |
| `1079/9` | `graid.openGacha` (`msg.CostReward`) | S→C | `1079/9` | graid | SCHEMA | `cs/graid/graid.proto` |
| `1079/10` | `graid.recvPointReward` (`uint32`) | C→S | `1079/10` | graid | SCHEMA | `cs/graid/graid.proto` |
| `1079/10` | `graid.recvPointReward` (`msg.Reward`) | S→C | `1079/10` | graid | SCHEMA | `cs/graid/graid.proto` |
| `1079/11` | `graid.openBossDamageRecord` (`graid.Up_OpenBossDamageRecord`) | C→S | `1079/11` | graid | SCHEMA | `cs/graid/graid.proto` |
| `1079/11` | `graid.openBossDamageRecord` (`graid.Dn_OpenBossDamageRecord`) | S→C | `1079/11` | graid | SCHEMA | `cs/graid/graid.proto` |
| `1080/1` | `play_lab.openPanel` (`uint32`) | C→S | `1080/1` | play_lab | SCHEMA | `cs/play_lab/play_lab.proto` |
| `1080/1` | `play_lab.openPanel` (`msg.PlayLab`) | S→C | `1080/1` | play_lab | SCHEMA | `cs/play_lab/play_lab.proto` |
| `1080/2` | `play_lab.startBattle` (`cs_common.Up_StartBattle`) | C→S | `1080/2` | play_lab | SCHEMA | `cs/play_lab/play_lab.proto` |
| `1080/2` | `play_lab.startBattle` (`cs_common.Dn_StartBattle`) | S→C | `1080/2` | play_lab | SCHEMA | `cs/play_lab/play_lab.proto` |
| `1080/3` | `play_lab.endBattle` (`cs_common.Up_EndBattle`) | C→S | `1080/3` | play_lab | SCHEMA | `cs/play_lab/play_lab.proto` |
| `1080/3` | `play_lab.endBattle` (`play_lab.Dn_EndBattle`) | S→C | `1080/3` | play_lab | SCHEMA | `cs/play_lab/play_lab.proto` |
| `1081/1` | `championship.openPanel` (`msg.Empty`) | C→S | `1081/1` | championship | SCHEMA | `cs/championship/championship.proto` |
| `1081/1` | `championship.openPanel` (`championship.Dn_OpenPanel`) | S→C | `1081/1` | championship | SCHEMA | `cs/championship/championship.proto` |
| `1081/2` | `championship.setFormation` (`championship.Up_SetFormation`) | C→S | `1081/2` | championship | SCHEMA | `cs/championship/championship.proto` |
| `1081/2` | `championship.setFormation` (`msg.Empty`) | S→C | `1081/2` | championship | SCHEMA | `cs/championship/championship.proto` |
| `1081/3` | `championship.queryRecord` (`int64`) | C→S | `1081/3` | championship | SCHEMA | `cs/championship/championship.proto` |
| `1081/3` | `championship.queryRecord` (`championship.Dn_QueryRecord`) | S→C | `1081/3` | championship | SCHEMA | `cs/championship/championship.proto` |
| `1081/4` | `championship.recvBattleReward` (`championship.Up_RecvBattleReward`) | C→S | `1081/4` | championship | SCHEMA | `cs/championship/championship.proto` |
| `1081/4` | `championship.recvBattleReward` (`msg.Reward`) | S→C | `1081/4` | championship | SCHEMA | `cs/championship/championship.proto` |
| `1081/5` | `championship.recvRankReward` (`msg.Empty`) | C→S | `1081/5` | championship | SCHEMA | `cs/championship/championship.proto` |
| `1081/5` | `championship.recvRankReward` (`championship.Dn_RecvRankReward`) | S→C | `1081/5` | championship | SCHEMA | `cs/championship/championship.proto` |
| `1081/11` | `championship.bet` (`championship.Up_Bet`) | C→S | `1081/11` | championship | SCHEMA | `cs/championship/championship.proto` |
| `1081/11` | `championship.bet` (`championship.Dn_Bet`) | S→C | `1081/11` | championship | SCHEMA | `cs/championship/championship.proto` |
| `1081/12` | `championship.betRecvReward` (`msg.Empty`) | C→S | `1081/12` | championship | SCHEMA | `cs/championship/championship.proto` |
| `1081/12` | `championship.betRecvReward` (`championship.Dn_RecvBetReward`) | S→C | `1081/12` | championship | SCHEMA | `cs/championship/championship.proto` |
| `1082/1` | `exchange.openPanel` (`uint32`) | C→S | `1082/1` | exchange | SCHEMA | `cs/exchange/exchange.proto` |
| `1082/1` | `exchange.openPanel` (`exchange.Dn_OpenPanel`) | S→C | `1082/1` | exchange | SCHEMA | `cs/exchange/exchange.proto` |
| `1082/2` | `exchange.buy` (`exchange.Up_Buy`) | C→S | `1082/2` | exchange | SCHEMA | `cs/exchange/exchange.proto` |
| `1082/2` | `exchange.buy` (`msg.CostReward`) | S→C | `1082/2` | exchange | SCHEMA | `cs/exchange/exchange.proto` |
| `1082/3` | `exchange.setRemind` (`exchange.Up_SetRemind`) | C→S | `1082/3` | exchange | SCHEMA | `cs/exchange/exchange.proto` (hot update 1463096 only) |
| `1082/3` | `exchange.setRemind` (`msg.Empty`) | S→C | `1082/3` | exchange | SCHEMA | `cs/exchange/exchange.proto` (hot update 1463096 only) |
| `1083/1` | `idol_tower.openPanel` (`msg.Empty`) | C→S | `1083/1` | idol_tower | DECODED | `cs/idol_tower/idol_tower.proto`; decoded: yes |
| `1083/1` | `idol_tower.openPanel` (`idol_tower.Dn_OpenPanel`) | S→C | `1083/1` | idol_tower | DECODED | `cs/idol_tower/idol_tower.proto`; decoded: yes |
| `1083/2` | `idol_tower.queryTower` (`uint32`) | C→S | `1083/2` | idol_tower | SCHEMA | `cs/idol_tower/idol_tower.proto` |
| `1083/2` | `idol_tower.queryTower` (`msg.IdolTowerTrial`) | S→C | `1083/2` | idol_tower | SCHEMA | `cs/idol_tower/idol_tower.proto` |
| `1083/3` | `idol_tower.moppingUp` (`idol_tower.Up_MoppingUp`) | C→S | `1083/3` | idol_tower | DECODED | `cs/idol_tower/idol_tower.proto`; decoded: yes |
| `1083/3` | `idol_tower.moppingUp` (`idol_tower.Dn_MoppingUp`) | S→C | `1083/3` | idol_tower | DECODED | `cs/idol_tower/idol_tower.proto`; decoded: yes |
| `1083/4` | `idol_tower.startBattle` (`idol_tower.Up_StartBattle`) | C→S | `1083/4` | idol_tower | DECODED | `cs/idol_tower/idol_tower.proto`; decoded: yes |
| `1083/4` | `idol_tower.startBattle` (`cs_common.Dn_StartBattle`) | S→C | `1083/4` | idol_tower | DECODED | `cs/idol_tower/idol_tower.proto`; decoded: yes |
| `1083/5` | `idol_tower.endBattle` (`idol_tower.Up_EndBattle`) | C→S | `1083/5` | idol_tower | DECODED | `cs/idol_tower/idol_tower.proto`; decoded: yes |
| `1083/5` | `idol_tower.endBattle` (`idol_tower.Dn_EndBattle`) | S→C | `1083/5` | idol_tower | DECODED | `cs/idol_tower/idol_tower.proto`; decoded: yes |
| `1083/6` | `idol_tower.overwhelm` (`uint32`) | C→S | `1083/6` | idol_tower | DECODED | `cs/idol_tower/idol_tower.proto`; decoded: yes |
| `1083/6` | `idol_tower.overwhelm` (`idol_tower.Dn_Overwhelm`) | S→C | `1083/6` | idol_tower | DECODED | `cs/idol_tower/idol_tower.proto`; decoded: yes |
| `1084/1` | `gem.openPanel` (`msg.Empty`) | C→S | `1084/1` | gem | DECODED | `cs/gem/gem.proto`; decoded: yes |
| `1084/1` | `gem.openPanel` (`gem.Dn_OpenPanel`) | S→C | `1084/1` | gem | DECODED | `cs/gem/gem.proto`; decoded: yes |
| `1084/2` | `gem.wearGems` (`gem.Up_WearGems`) | C→S | `1084/2` | gem | SCHEMA | `cs/gem/gem.proto` |
| `1084/2` | `gem.wearGems` (`msg.Empty`) | S→C | `1084/2` | gem | SCHEMA | `cs/gem/gem.proto` |
| `1084/3` | `gem.recycle` (`msg.Empty`) | C→S | `1084/3` | gem | SCHEMA | `cs/gem/gem.proto` |
| `1084/3` | `gem.recycle` (`msg.CostReward`) | S→C | `1084/3` | gem | SCHEMA | `cs/gem/gem.proto` |
| `1084/4` | `gem.forgeAndWear` (`gem.Up_ForgeAndWear`) | C→S | `1084/4` | gem | SCHEMA | `cs/gem/gem.proto` |
| `1084/4` | `gem.forgeAndWear` (`msg.CostReward`) | S→C | `1084/4` | gem | SCHEMA | `cs/gem/gem.proto` |
| `1085/1` | `workshop.openPanel` (`msg.Empty`) | C→S | `1085/1` | workshop | SCHEMA | `cs/workshop/workshop.proto` |
| `1085/1` | `workshop.openPanel` (`workshop.Dn_OpenPanel`) | S→C | `1085/1` | workshop | SCHEMA | `cs/workshop/workshop.proto` |
| `1085/2` | `workshop.startRound` (`msg.Empty`) | C→S | `1085/2` | workshop | SCHEMA | `cs/workshop/workshop.proto` |
| `1085/2` | `workshop.startRound` (`workshop.Dn_StartRound`) | S→C | `1085/2` | workshop | SCHEMA | `cs/workshop/workshop.proto` |
| `1085/3` | `workshop.openReward` (`msg.Empty`) | C→S | `1085/3` | workshop | SCHEMA | `cs/workshop/workshop.proto` |
| `1085/3` | `workshop.openReward` (`workshop.Dn_OpenReward`) | S→C | `1085/3` | workshop | SCHEMA | `cs/workshop/workshop.proto` |
| `1085/4` | `workshop.chooseReward` (`uint32`) | C→S | `1085/4` | workshop | SCHEMA | `cs/workshop/workshop.proto` |
| `1085/4` | `workshop.chooseReward` (`workshop.Dn_ChooseReward`) | S→C | `1085/4` | workshop | SCHEMA | `cs/workshop/workshop.proto` |
| `1085/5` | `workshop.restart` (`msg.Empty`) | C→S | `1085/5` | workshop | SCHEMA | `cs/workshop/workshop.proto` |
| `1085/5` | `workshop.restart` (`msg.Empty`) | S→C | `1085/5` | workshop | SCHEMA | `cs/workshop/workshop.proto` |
| `1086/1` | `reward_hub.recvRewards` (`reward_hub.Up_RecvReward`) | C→S | `1086/1` | reward_hub | DECODED | `cs/reward_hub/reward_hub.proto`; decoded: yes |
| `1086/1` | `reward_hub.recvRewards` (`reward_hub.Dn_RecvReward`) | S→C | `1086/1` | reward_hub | DECODED | `cs/reward_hub/reward_hub.proto`; decoded: yes |
| `1087/1` | `chat.queryChatChannels` (`chat.Up_QueryChatChannels`) | C→S | `1087/1` | chat | SCHEMA | `cs/chat/chat.proto` |
| `1087/1` | `chat.queryChatChannels` (`chat.Dn_QueryChatChannels`) | S→C | `1087/1` | chat | SCHEMA | `cs/chat/chat.proto` |
| `1087/2` | `chat.setChannel` (`msg.GlobalChatChannel`) | C→S | `1087/2` | chat | SCHEMA | `cs/chat/chat.proto` |
| `1087/2` | `chat.setChannel` (`msg.Empty`) | S→C | `1087/2` | chat | SCHEMA | `cs/chat/chat.proto` |
| `1087/3` | `chat.queryEmojis` (`msg.Empty`) | C→S | `1087/3` | chat | DECODED | `cs/chat/chat.proto`; decoded: yes |
| `1087/3` | `chat.queryEmojis` (`chat.Dn_QueryEmojis`) | S→C | `1087/3` | chat | DECODED | `cs/chat/chat.proto`; decoded: yes |
| `1088/1` | `guild_exchange.openPanel` (`uint32`) | C→S | `1088/1` | guild_exchange | SCHEMA | `cs/guild_exchange/guild_exchange.proto` |
| `1088/1` | `guild_exchange.openPanel` (`guild_exchange.Dn_OpenPanel`) | S→C | `1088/1` | guild_exchange | SCHEMA | `cs/guild_exchange/guild_exchange.proto` |
| `1088/2` | `guild_exchange.buy` (`guild_exchange.Up_BuyOrDonate`) | C→S | `1088/2` | guild_exchange | SCHEMA | `cs/guild_exchange/guild_exchange.proto` |
| `1088/2` | `guild_exchange.buy` (`guild_exchange.Dn_BuyOrDonate`) | S→C | `1088/2` | guild_exchange | SCHEMA | `cs/guild_exchange/guild_exchange.proto` |
| `1088/3` | `guild_exchange.donate` (`guild_exchange.Up_BuyOrDonate`) | C→S | `1088/3` | guild_exchange | SCHEMA | `cs/guild_exchange/guild_exchange.proto` |
| `1088/3` | `guild_exchange.donate` (`guild_exchange.Dn_BuyOrDonate`) | S→C | `1088/3` | guild_exchange | SCHEMA | `cs/guild_exchange/guild_exchange.proto` |
| `1089/1` | `duel.openPanel` (`msg.Empty`) | C→S | `1089/1` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/1` | `duel.openPanel` (`duel.Dn_Panel`) | S→C | `1089/1` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/2` | `duel.startTour` (`msg.Empty`) | C→S | `1089/2` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/2` | `duel.startTour` (`duel.Dn_StartTour`) | S→C | `1089/2` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/3` | `duel.endTour` (`msg.Empty`) | C→S | `1089/3` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/3` | `duel.endTour` (`duel.Dn_EndTour`) | S→C | `1089/3` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/4` | `duel.openOuterPanel` (`msg.Empty`) | C→S | `1089/4` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/4` | `duel.openOuterPanel` (`duel.Dn_OuterPanel`) | S→C | `1089/4` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/5` | `duel.chooseBornID` (`uint32`) | C→S | `1089/5` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/5` | `duel.chooseBornID` (`duel.Dn_ChooseBorn`) | S→C | `1089/5` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/6` | `duel.wearArtifact` (`duel.Up_WearArtifact`) | C→S | `1089/6` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/6` | `duel.wearArtifact` (`duel.Dn_WearArtifact`) | S→C | `1089/6` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/7` | `duel.exchangeArtifact` (`duel.Up_ExchangeArtifact`) | C→S | `1089/7` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/7` | `duel.exchangeArtifact` (`duel.Dn_ExchangeArtifact`) | S→C | `1089/7` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/8` | `duel.refreshShop` (`msg.Empty`) | C→S | `1089/8` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/8` | `duel.refreshShop` (`duel.Dn_RefreshShop`) | S→C | `1089/8` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/9` | `duel.lockShopGood` (`uint32`) | C→S | `1089/9` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/9` | `duel.lockShopGood` (`msg.Empty`) | S→C | `1089/9` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/10` | `duel.unlockShopGood` (`uint32`) | C→S | `1089/10` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/10` | `duel.unlockShopGood` (`msg.Empty`) | S→C | `1089/10` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/11` | `duel.buyShopGood` (`uint32`) | C→S | `1089/11` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/11` | `duel.buyShopGood` (`msg.CostReward`) | S→C | `1089/11` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/12` | `duel.sellHero` (`uint32`) | C→S | `1089/12` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/12` | `duel.sellHero` (`msg.Reward`) | S→C | `1089/12` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/13` | `duel.chooseFairyArg` (`uint32`) | C→S | `1089/13` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/13` | `duel.chooseFairyArg` (`duel.Dn_ChooseFairyArg`) | S→C | `1089/13` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/14` | `duel.queryHistory` (`msg.Empty`) | C→S | `1089/14` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/14` | `duel.queryHistory` (`duel.Dn_QueryHistory`) | S→C | `1089/14` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/15` | `duel.buyTicket` (`msg.Empty`) | C→S | `1089/15` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/15` | `duel.buyTicket` (`duel.Dn_BuyTicket`) | S→C | `1089/15` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/16` | `duel.matchBattle` (`msg.Empty`) | C→S | `1089/16` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/16` | `duel.matchBattle` (`duel.Dn_MatchBattle`) | S→C | `1089/16` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/17` | `duel.setBtFormation` (`duel.Up_SetBtFormation`) | C→S | `1089/17` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/17` | `duel.setBtFormation` (`duel.Dn_SetBtFormation`) | S→C | `1089/17` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/18` | `duel.nextBtPhase` (`enumx.DuelBtPhase`) | C→S | `1089/18` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1089/18` | `duel.nextBtPhase` (`duel.Dn_NextBtPhase`) | S→C | `1089/18` | duel | SCHEMA | `cs/duel/duel.proto` |
| `1090/1` | `grid_reward.openPanel` (`msg.Empty`) | C→S | `1090/1` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1090/1` | `grid_reward.openPanel` (`grid_reward.Dn_OpenPanel`) | S→C | `1090/1` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1090/2` | `grid_reward.usePoint` (`uint32`) | C→S | `1090/2` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1090/2` | `grid_reward.usePoint` (`grid_reward.Dn_UsePoint`) | S→C | `1090/2` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1090/3` | `grid_reward.finishEvent` (`grid_reward.Up_FinishEvent`) | C→S | `1090/3` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1090/3` | `grid_reward.finishEvent` (`cs_common.Dn_GridRewardEntry`) | S→C | `1090/3` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1090/4` | `grid_reward.forgiveEvent` (`grid_reward.Up_ForgiveEvent`) | C→S | `1090/4` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1090/4` | `grid_reward.forgiveEvent` (`cs_common.Dn_GridRewardEntry`) | S→C | `1090/4` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1090/5` | `grid_reward.openLastReward` (`msg.Empty`) | C→S | `1090/5` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1090/5` | `grid_reward.openLastReward` (`grid_reward.Dn_OpenLastReward`) | S→C | `1090/5` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1090/6` | `grid_reward.recvLastReward` (`uint32`) | C→S | `1090/6` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1090/6` | `grid_reward.recvLastReward` (`msg.Reward`) | S→C | `1090/6` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1090/7` | `grid_reward.refreshLastReward` (`uint32`) | C→S | `1090/7` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1090/7` | `grid_reward.refreshLastReward` (`grid_reward.Dn_RefreshLastReward`) | S→C | `1090/7` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1090/8` | `grid_reward.queryGuildPointList` (`msg.Empty`) | C→S | `1090/8` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1090/8` | `grid_reward.queryGuildPointList` (`grid_reward.Dn_QueryGuildPointList`) | S→C | `1090/8` | grid_reward | SCHEMA | `cs/grid_reward/grid_reward.proto` |
| `1091/1` | `fish_market.openMarket` (`msg.Empty`) | C→S | `1091/1` | fish_market | SCHEMA | `cs/fish_market/fish_market.proto` |
| `1091/1` | `fish_market.openMarket` (`fish_market.Dn_OpenMarket`) | S→C | `1091/1` | fish_market | SCHEMA | `cs/fish_market/fish_market.proto` |
| `1091/2` | `fish_market.sellPearl` (`fish_market.Up_SellPearl`) | C→S | `1091/2` | fish_market | SCHEMA | `cs/fish_market/fish_market.proto` |
| `1091/2` | `fish_market.sellPearl` (`fish_market.Dn_SellPearl`) | S→C | `1091/2` | fish_market | SCHEMA | `cs/fish_market/fish_market.proto` |
| `1091/3` | `fish_market.visitMarket` (`int64`) | C→S | `1091/3` | fish_market | SCHEMA | `cs/fish_market/fish_market.proto` |
| `1091/3` | `fish_market.visitMarket` (`fish_market.Dn_VisitMarket`) | S→C | `1091/3` | fish_market | SCHEMA | `cs/fish_market/fish_market.proto` |
| `1091/4` | `fish_market.queryRecordsAndRecvBonus` (`msg.Empty`) | C→S | `1091/4` | fish_market | SCHEMA | `cs/fish_market/fish_market.proto` |
| `1091/4` | `fish_market.queryRecordsAndRecvBonus` (`fish_market.Dn_QueryRecordsAndRecvBonus`) | S→C | `1091/4` | fish_market | SCHEMA | `cs/fish_market/fish_market.proto` |
| `1091/5` | `fish_market.submitFishOrder` (`fish_market.Up_SubmitFishOrder`) | C→S | `1091/5` | fish_market | SCHEMA | `cs/fish_market/fish_market.proto` |
| `1091/5` | `fish_market.submitFishOrder` (`fish_market.Dn_SubmitFishOrder`) | S→C | `1091/5` | fish_market | SCHEMA | `cs/fish_market/fish_market.proto` |
| `1091/6` | `fish_market.reportFishMarketShare` (`msg.ChatDynMsg`) | C→S | `1091/6` | fish_market | SCHEMA | `cs/fish_market/fish_market.proto` |
| `1091/6` | `fish_market.reportFishMarketShare` (`msg.Empty`) | S→C | `1091/6` | fish_market | SCHEMA | `cs/fish_market/fish_market.proto` |
| `1092/1` | `sparring.openPanel` (`msg.Empty`) | C→S | `1092/1` | sparring | SCHEMA | `cs/sparring/sparring.proto` |
| `1092/1` | `sparring.openPanel` (`sparring.Dn_OpenPanel`) | S→C | `1092/1` | sparring | SCHEMA | `cs/sparring/sparring.proto` |
| `1092/2` | `sparring.challenge` (`cs_common.Up_AutoBattle`) | C→S | `1092/2` | sparring | SCHEMA | `cs/sparring/sparring.proto` |
| `1092/2` | `sparring.challenge` (`cs_common.Dn_AutoBattle`) | S→C | `1092/2` | sparring | SCHEMA | `cs/sparring/sparring.proto` |
| `1092/3` | `sparring.setDefence` (`sparring.Up_SetDefence`) | C→S | `1092/3` | sparring | SCHEMA | `cs/sparring/sparring.proto` |
| `1092/3` | `sparring.setDefence` (`msg.CD`) | S→C | `1092/3` | sparring | SCHEMA | `cs/sparring/sparring.proto` |
| `1092/4` | `sparring.queryHis` (`msg.Empty`) | C→S | `1092/4` | sparring | SCHEMA | `cs/sparring/sparring.proto` |
| `1092/4` | `sparring.queryHis` (`sparring.Dn_QueryHis`) | S→C | `1092/4` | sparring | SCHEMA | `cs/sparring/sparring.proto` |
| `1092/5` | `sparring.queryOppo` (`int64`) | C→S | `1092/5` | sparring | SCHEMA | `cs/sparring/sparring.proto` |
| `1092/5` | `sparring.queryOppo` (`sparring.Dn_QueryOppo`) | S→C | `1092/5` | sparring | SCHEMA | `cs/sparring/sparring.proto` |
| `1093/1` | `idle.queryIdle` (`msg.Empty`) | C→S | `1093/1` | idle | DECODED | `cs/idle/idle.proto`; decoded: yes |
| `1093/1` | `idle.queryIdle` (`idle.Dn_QueryIdle`) | S→C | `1093/1` | idle | DECODED | `cs/idle/idle.proto`; decoded: yes |
| `1093/2` | `idle.drawIdle` (`msg.Empty`) | C→S | `1093/2` | idle | DECODED | `cs/idle/idle.proto`; decoded: yes |
| `1093/2` | `idle.drawIdle` (`idle.Dn_DrawIdle`) | S→C | `1093/2` | idle | DECODED | `cs/idle/idle.proto`; decoded: yes |
| `1093/3` | `idle.quickIdleFree` (`msg.Empty`) | C→S | `1093/3` | idle | DECODED | `cs/idle/idle.proto`; decoded: yes |
| `1093/3` | `idle.quickIdleFree` (`idle.Dn_QuickIdle`) | S→C | `1093/3` | idle | DECODED | `cs/idle/idle.proto`; decoded: yes |
| `1093/4` | `idle.quickIdlePay` (`msg.Empty`) | C→S | `1093/4` | idle | DECODED | `cs/idle/idle.proto`; decoded: yes |
| `1093/4` | `idle.quickIdlePay` (`idle.Dn_QuickIdle`) | S→C | `1093/4` | idle | DECODED | `cs/idle/idle.proto`; decoded: yes |
| `1093/5` | `idle.quickHisIdleFree` (`int64`) | C→S | `1093/5` | idle | SCHEMA | `cs/idle/idle.proto` |
| `1093/5` | `idle.quickHisIdleFree` (`idle.Dn_QuickHisIdle`) | S→C | `1093/5` | idle | SCHEMA | `cs/idle/idle.proto` |
| `1093/6` | `idle.quickHisIdlePay` (`int64`) | C→S | `1093/6` | idle | SCHEMA | `cs/idle/idle.proto` |
| `1093/6` | `idle.quickHisIdlePay` (`idle.Dn_QuickHisIdle`) | S→C | `1093/6` | idle | SCHEMA | `cs/idle/idle.proto` |
| `1093/7` | `idle.quickHisIdleFreeAll` (`msg.Empty`) | C→S | `1093/7` | idle | SCHEMA | `cs/idle/idle.proto` |
| `1093/7` | `idle.quickHisIdleFreeAll` (`idle.Dn_QuickHisIdleAll`) | S→C | `1093/7` | idle | SCHEMA | `cs/idle/idle.proto` |
| `1093/8` | `idle.quickHisIdlePayAll` (`msg.Empty`) | C→S | `1093/8` | idle | SCHEMA | `cs/idle/idle.proto` |
| `1093/8` | `idle.quickHisIdlePayAll` (`idle.Dn_QuickHisIdleAll`) | S→C | `1093/8` | idle | SCHEMA | `cs/idle/idle.proto` |
| `1094/1` | `achv.openPanel` (`achv.Up_OpenPanel`) | C→S | `1094/1` | achv | SCHEMA | `cs/achv/achv.proto` |
| `1094/1` | `achv.openPanel` (`achv.Dn_OpenPanel`) | S→C | `1094/1` | achv | SCHEMA | `cs/achv/achv.proto` |
| `1094/2` | `achv.finishAchv` (`uint32`) | C→S | `1094/2` | achv | SCHEMA | `cs/achv/achv.proto` |
| `1094/2` | `achv.finishAchv` (`msg.Empty`) | S→C | `1094/2` | achv | SCHEMA | `cs/achv/achv.proto` |
| `1094/3` | `achv.recvReward` (`uint32`) | C→S | `1094/3` | achv | SCHEMA | `cs/achv/achv.proto` |
| `1094/3` | `achv.recvReward` (`msg.Reward`) | S→C | `1094/3` | achv | SCHEMA | `cs/achv/achv.proto` |
| `1095/1` | `ice_block.openPanel` (`uint32`) | C→S | `1095/1` | ice_block | SCHEMA | `cs/ice_block/ice_block.proto` |
| `1095/1` | `ice_block.openPanel` (`msg.IceBlock`) | S→C | `1095/1` | ice_block | SCHEMA | `cs/ice_block/ice_block.proto` |
| `1095/2` | `ice_block.uncover` (`uint32`) | C→S | `1095/2` | ice_block | SCHEMA | `cs/ice_block/ice_block.proto` |
| `1095/2` | `ice_block.uncover` (`ice_block.Dn_Uncover`) | S→C | `1095/2` | ice_block | SCHEMA | `cs/ice_block/ice_block.proto` |
| `1095/3` | `ice_block.recvFinishReward` (`uint32`) | C→S | `1095/3` | ice_block | SCHEMA | `cs/ice_block/ice_block.proto` |
| `1095/3` | `ice_block.recvFinishReward` (`msg.Reward`) | S→C | `1095/3` | ice_block | SCHEMA | `cs/ice_block/ice_block.proto` |
| `1096/1` | `hero_trial.openPanel` (`msg.Empty`) | C→S | `1096/1` | hero_trial | SCHEMA | `cs/hero_trial/hero_trial.proto` |
| `1096/1` | `hero_trial.openPanel` (`hero_trial.Dn_OpenPanel`) | S→C | `1096/1` | hero_trial | SCHEMA | `cs/hero_trial/hero_trial.proto` |
| `1096/2` | `hero_trial.startBattle` (`cs_common.Up_StartBattle`) | C→S | `1096/2` | hero_trial | SCHEMA | `cs/hero_trial/hero_trial.proto` |
| `1096/2` | `hero_trial.startBattle` (`cs_common.Dn_StartBattle`) | S→C | `1096/2` | hero_trial | SCHEMA | `cs/hero_trial/hero_trial.proto` |
| `1096/3` | `hero_trial.endBattle` (`cs_common.Up_EndBattle`) | C→S | `1096/3` | hero_trial | SCHEMA | `cs/hero_trial/hero_trial.proto` |
| `1096/3` | `hero_trial.endBattle` (`hero_trial.Dn_EndBattle`) | S→C | `1096/3` | hero_trial | SCHEMA | `cs/hero_trial/hero_trial.proto` |
| `1097/1` | `access_code.queryStats` (`access_code.Up_QueryStats`) | C→S | `1097/1` | access_code | SCHEMA | `cs/access_code/access_code.proto` |
| `1097/1` | `access_code.queryStats` (`access_code.Dn_QueryStats`) | S→C | `1097/1` | access_code | SCHEMA | `cs/access_code/access_code.proto` |
| `1097/2` | `access_code.queryCode` (`string`) | C→S | `1097/2` | access_code | SCHEMA | `cs/access_code/access_code.proto` |
| `1097/2` | `access_code.queryCode` (`access_code.Dn_QueryCode`) | S→C | `1097/2` | access_code | SCHEMA | `cs/access_code/access_code.proto` |
| `1098/1` | `guild_war.openPanel` (`msg.Empty`) | C→S | `1098/1` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/1` | `guild_war.openPanel` (`guild_war.Dn_OpenPanel`) | S→C | `1098/1` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/2` | `guild_war.exitPanel` (`msg.Empty`) | C→S | `1098/2` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/2` | `guild_war.exitPanel` (`msg.Empty`) | S→C | `1098/2` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/3` | `guild_war.setTeams` (`guild_war.Up_SetTeams`) | C→S | `1098/3` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/3` | `guild_war.setTeams` (`msg.Empty`) | S→C | `1098/3` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/4` | `guild_war.setPos` (`guild_war.Up_SetPos`) | C→S | `1098/4` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/4` | `guild_war.setPos` (`msg.Empty`) | S→C | `1098/4` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/5` | `guild_war.setTeamDeploy` (`guild_war.Up_SetTeamDeploy`) | C→S | `1098/5` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/5` | `guild_war.setTeamDeploy` (`msg.Empty`) | S→C | `1098/5` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/6` | `guild_war.setCommand` (`guild_war.Up_SetCommand`) | C→S | `1098/6` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/6` | `guild_war.setCommand` (`msg.Empty`) | S→C | `1098/6` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/7` | `guild_war.queryTeams` (`guild_war.Up_QueryTeams`) | C→S | `1098/7` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/7` | `guild_war.queryTeams` (`guild_war.Dn_QueryTeams`) | S→C | `1098/7` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/8` | `guild_war.setVanguard` (`guild_war.Up_SetVanguard`) | C→S | `1098/8` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/8` | `guild_war.setVanguard` (`msg.Empty`) | S→C | `1098/8` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/9` | `guild_war.setCustomCommand` (`guild_war.Up_SetCustomCommand`) | C→S | `1098/9` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/9` | `guild_war.setCustomCommand` (`msg.Empty`) | S→C | `1098/9` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/10` | `guild_war.setSiegeWeapon` (`guild_war.Up_SetSiegeWeapon`) | C→S | `1098/10` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/10` | `guild_war.setSiegeWeapon` (`msg.Empty`) | S→C | `1098/10` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/12` | `guild_war.queryOtherGuild` (`int64`) | C→S | `1098/12` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/12` | `guild_war.queryOtherGuild` (`guild_war.Dn_QueryOtherGuild`) | S→C | `1098/12` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/14` | `guild_war.queryContrib` (`guild_war.Up_QueryContrib`) | C→S | `1098/14` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/14` | `guild_war.queryContrib` (`msg.GuildWarRecordMemberContrib`) | S→C | `1098/14` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/16` | `guild_war.openHistoryLive` (`guild_war.Up_OpenHistory`) | C→S | `1098/16` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/16` | `guild_war.openHistoryLive` (`guild_war.Dn_OpenHistoryPanel`) | S→C | `1098/16` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/18` | `guild_war.openHistoryRoundReport` (`guild_war.Up_OpenHistory`) | C→S | `1098/18` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/18` | `guild_war.openHistoryRoundReport` (`guild_war.Dn_GuildWarRecordSummary`) | S→C | `1098/18` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/19` | `guild_war.openHistoryMatchReport` (`uint32`) | C→S | `1098/19` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/19` | `guild_war.openHistoryMatchReport` (`guild_war.Dn_MatchReport`) | S→C | `1098/19` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/20` | `guild_war.openSkirmishPanel` (`msg.Empty`) | C→S | `1098/20` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/20` | `guild_war.openSkirmishPanel` (`guild_war.Dn_OpenSkirmishPanel`) | S→C | `1098/20` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/21` | `guild_war.setNemesisGuild` (`int64`) | C→S | `1098/21` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/21` | `guild_war.setNemesisGuild` (`guild_war.Dn_SetNemesis`) | S→C | `1098/21` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/22` | `guild_war.refreshSkirmishOppo` (`msg.Empty`) | C→S | `1098/22` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/22` | `guild_war.refreshSkirmishOppo` (`guild_war.Dn_RefreshSkirmishOppo`) | S→C | `1098/22` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/23` | `guild_war.startSkirmishBattle` (`guild_war.Up_StartSkirmishBattle`) | C→S | `1098/23` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/23` | `guild_war.startSkirmishBattle` (`guild_war.Dn_StartSkirmishBattle`) | S→C | `1098/23` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/24` | `guild_war.querySkirmishHis` (`msg.Empty`) | C→S | `1098/24` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1098/24` | `guild_war.querySkirmishHis` (`guild_war.Dn_QuerySkirmishHis`) | S→C | `1098/24` | guild_war | SCHEMA | `cs/guild_war/guild_war.proto` |
| `1099/1` | `portal.openPanel` (`portal.Up_OpenPanel`) | C→S | `1099/1` | portal | DECODED | `cs/portal/portal.proto`; decoded: yes |
| `1099/1` | `portal.openPanel` (`portal.Dn_OpenPanel`) | S→C | `1099/1` | portal | DECODED | `cs/portal/portal.proto`; decoded: yes |
| `1100/1` | `guild_war_signup.openPanel` (`msg.Empty`) | C→S | `1100/1` | guild_war_signup | SCHEMA | `cs/guild_war_signup/guild_war_signup.proto` |
| `1100/1` | `guild_war_signup.openPanel` (`guild_war_signup.Dn_OpenPanel`) | S→C | `1100/1` | guild_war_signup | SCHEMA | `cs/guild_war_signup/guild_war_signup.proto` |
| `1100/2` | `guild_war_signup.openManagePanel` (`msg.Empty`) | C→S | `1100/2` | guild_war_signup | SCHEMA | `cs/guild_war_signup/guild_war_signup.proto` |
| `1100/2` | `guild_war_signup.openManagePanel` (`guild_war_signup.Dn_OpenManagePanel`) | S→C | `1100/2` | guild_war_signup | SCHEMA | `cs/guild_war_signup/guild_war_signup.proto` |
| `1100/3` | `guild_war_signup.apply` (`guild_war_signup.Up_Apply`) | C→S | `1100/3` | guild_war_signup | SCHEMA | `cs/guild_war_signup/guild_war_signup.proto` |
| `1100/3` | `guild_war_signup.apply` (`msg.Empty`) | S→C | `1100/3` | guild_war_signup | SCHEMA | `cs/guild_war_signup/guild_war_signup.proto` |
| `1100/4` | `guild_war_signup.query` (`msg.Empty`) | C→S | `1100/4` | guild_war_signup | SCHEMA | `cs/guild_war_signup/guild_war_signup.proto` |
| `1100/4` | `guild_war_signup.query` (`guild_war_signup.Dn_Query`) | S→C | `1100/4` | guild_war_signup | SCHEMA | `cs/guild_war_signup/guild_war_signup.proto` |
| `1100/5` | `guild_war_signup.setCombat` (`guild_war_signup.Up_SetCombat`) | C→S | `1100/5` | guild_war_signup | SCHEMA | `cs/guild_war_signup/guild_war_signup.proto` |
| `1100/5` | `guild_war_signup.setCombat` (`msg.Empty`) | S→C | `1100/5` | guild_war_signup | SCHEMA | `cs/guild_war_signup/guild_war_signup.proto` |
| `1100/6` | `guild_war_signup.previewTeams` (`int64`) | C→S | `1100/6` | guild_war_signup | SCHEMA | `cs/guild_war_signup/guild_war_signup.proto` |
| `1100/6` | `guild_war_signup.previewTeams` (`guild_war_signup.Dn_PreviewTeams`) | S→C | `1100/6` | guild_war_signup | SCHEMA | `cs/guild_war_signup/guild_war_signup.proto` |
| `1101/1` | `impulse.queryImpulse` (`msg.Empty`) | C→S | `1101/1` | impulse | SCHEMA | `cs/impulse/impulse.proto` |
| `1101/1` | `impulse.queryImpulse` (`cs_common.Dn_Impulse`) | S→C | `1101/1` | impulse | SCHEMA | `cs/impulse/impulse.proto` |
| `1101/2` | `impulse.remindFinish` (`uint32`) | C→S | `1101/2` | impulse | DECODED | `cs/impulse/impulse.proto`; decoded: yes |
| `1101/2` | `impulse.remindFinish` (`msg.Empty`) | S→C | `1101/2` | impulse | DECODED | `cs/impulse/impulse.proto`; decoded: yes |
| `1101/3` | `impulse.triggerImpulse` (`msg.Empty`) | C→S | `1101/3` | impulse | IMPLEMENTED | `cs/impulse/impulse.proto`; placeholder (empty reply: no offers; a captured reply outranks it), `gamelab/server/handlers/impulse.py` (SRV-13); request seen in an emulator run; decoded: yes |
| `1101/3` | `impulse.triggerImpulse` (`cs_common.Dn_Impulse`) | S→C | `1101/3` | impulse | IMPLEMENTED | `cs/impulse/impulse.proto`; placeholder (empty reply: no offers; a captured reply outranks it), `gamelab/server/handlers/impulse.py` (SRV-13); request seen in an emulator run; decoded: yes |
| `1102/1` | `module.unlockModule` (`enumx.Module`) | C→S | `1102/1` | module | SCHEMA | `cs/module/module.proto` |
| `1102/1` | `module.unlockModule` (`msg.Empty`) | S→C | `1102/1` | module | SCHEMA | `cs/module/module.proto` |
| `1103/1` | `quest.submit` (`quest.Up_Submit`) | C→S | `1103/1` | quest | DECODED | `cs/quest/quest.proto`; decoded: yes |
| `1103/1` | `quest.submit` (`msg.Reward`) | S→C | `1103/1` | quest | DECODED | `cs/quest/quest.proto`; decoded: yes |
| `1103/2` | `quest.recvGroupReward` (`uint32`) | C→S | `1103/2` | quest | SCHEMA | `cs/quest/quest.proto` |
| `1103/2` | `quest.recvGroupReward` (`msg.Reward`) | S→C | `1103/2` | quest | SCHEMA | `cs/quest/quest.proto` |
| `1104/1` | `homestead_social.enterOtherHomestead` (`homestead_social.Up_EnterOtherHomestead`) | C→S | `1104/1` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/1` | `homestead_social.enterOtherHomestead` (`homestead_social.Dn_EnterOtherHomestead`) | S→C | `1104/1` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/2` | `homestead_social.applyVisit` (`int64`) | C→S | `1104/2` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/2` | `homestead_social.applyVisit` (`msg.Empty`) | S→C | `1104/2` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/3` | `homestead_social.queryVisit` (`msg.Empty`) | C→S | `1104/3` | homestead_social | IMPLEMENTED | `cs/homestead_social/homestead_social.proto`; placeholder (an empty `visit`, the live reply's shape; a captured reply outranks it), `gamelab/server/handlers/homestead.py` (SRV-14); request seen in an emulator run; decoded: yes |
| `1104/3` | `homestead_social.queryVisit` (`homestead_social.Dn_QueryVisit`) | S→C | `1104/3` | homestead_social | IMPLEMENTED | `cs/homestead_social/homestead_social.proto`; placeholder (an empty `visit`, the live reply's shape; a captured reply outranks it), `gamelab/server/handlers/homestead.py` (SRV-14); request seen in an emulator run; decoded: yes |
| `1104/4` | `homestead_social.acceptVisit` (`int64`) | C→S | `1104/4` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/4` | `homestead_social.acceptVisit` (`msg.Empty`) | S→C | `1104/4` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/5` | `homestead_social.rejectVisit` (`int64`) | C→S | `1104/5` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/5` | `homestead_social.rejectVisit` (`msg.Empty`) | S→C | `1104/5` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/6` | `homestead_social.acceptAllVisits` (`homestead_social.Up_AcceptAllVisit`) | C→S | `1104/6` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/6` | `homestead_social.acceptAllVisits` (`msg.Empty`) | S→C | `1104/6` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/7` | `homestead_social.rejectAllVisits` (`msg.Empty`) | C→S | `1104/7` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/7` | `homestead_social.rejectAllVisits` (`msg.Empty`) | S→C | `1104/7` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/8` | `homestead_social.speedUpSendAssist` (`homestead_social.Up_SpeedUpSendAssist`) | C→S | `1104/8` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/8` | `homestead_social.speedUpSendAssist` (`msg.Empty`) | S→C | `1104/8` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/9` | `homestead_social.speedUpConfirmAssist` (`msg.Empty`) | C→S | `1104/9` | homestead_social | DECODED | `cs/homestead_social/homestead_social.proto`; decoded: yes |
| `1104/9` | `homestead_social.speedUpConfirmAssist` (`homestead_social.Dn_SpeedUpConfirmAssist`) | S→C | `1104/9` | homestead_social | DECODED | `cs/homestead_social/homestead_social.proto`; decoded: yes |
| `1104/10` | `homestead_social.queryHSSummaryList` (`homestead_social.Up_QueryHSSummaryList`) | C→S | `1104/10` | homestead_social | DECODED | `cs/homestead_social/homestead_social.proto`; decoded: yes |
| `1104/10` | `homestead_social.queryHSSummaryList` (`homestead_social.Dn_QueryHSSummaryList`) | S→C | `1104/10` | homestead_social | DECODED | `cs/homestead_social/homestead_social.proto`; decoded: yes |
| `1104/11` | `homestead_social.reportVisitRecord` (`homestead_social.Up_ReportVisitRecord`) | C→S | `1104/11` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/11` | `homestead_social.reportVisitRecord` (`msg.Empty`) | S→C | `1104/11` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/12` | `homestead_social.queryVisitRecords` (`uint32`) | C→S | `1104/12` | homestead_social | DECODED | `cs/homestead_social/homestead_social.proto`; decoded: yes |
| `1104/12` | `homestead_social.queryVisitRecords` (`msg.HSVisitRecord`) | S→C | `1104/12` | homestead_social | DECODED | `cs/homestead_social/homestead_social.proto`; decoded: yes |
| `1104/13` | `homestead_social.queryHomesteadVisitors` (`homestead_social.Up_HSSocialBase`) | C→S | `1104/13` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/13` | `homestead_social.queryHomesteadVisitors` (`homestead_social.Dn_QueryHomesteadVisitors`) | S→C | `1104/13` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/14` | `homestead_social.queryAggregation` (`homestead_social.Up_QueryAggregation`) | C→S | `1104/14` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1104/14` | `homestead_social.queryAggregation` (`cs_common.Dn_HSAggregation`) | S→C | `1104/14` | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `1105/1` | `mercenary.request` (`msg.MercenaryKey`) | C→S | `1105/1` | mercenary | SCHEMA | `cs/mercenary/mercenary.proto` |
| `1105/1` | `mercenary.request` (`mercenary.Dn_Request`) | S→C | `1105/1` | mercenary | SCHEMA | `cs/mercenary/mercenary.proto` |
| `1105/2` | `mercenary.cancel` (`msg.MercenaryKey`) | C→S | `1105/2` | mercenary | SCHEMA | `cs/mercenary/mercenary.proto` |
| `1105/2` | `mercenary.cancel` (`msg.MercenaryCD`) | S→C | `1105/2` | mercenary | SCHEMA | `cs/mercenary/mercenary.proto` |
| `1105/3` | `mercenary.support` (`mercenary.Up_Support`) | C→S | `1105/3` | mercenary | SCHEMA | `cs/mercenary/mercenary.proto` |
| `1105/3` | `mercenary.support` (`msg.Empty`) | S→C | `1105/3` | mercenary | SCHEMA | `cs/mercenary/mercenary.proto` |
| `1106/1` | `catch_match.finishGame` (`catch_match.Up_FinishGame`) | C→S | `1106/1` | catch_match | SCHEMA | `cs/catch_match/catch_match.proto` |
| `1106/1` | `catch_match.finishGame` (`catch_match.Dn_FinishGame`) | S→C | `1106/1` | catch_match | SCHEMA | `cs/catch_match/catch_match.proto` |
| `1106/2` | `catch_match.recvScoreReward` (`uint32`) | C→S | `1106/2` | catch_match | SCHEMA | `cs/catch_match/catch_match.proto` |
| `1106/2` | `catch_match.recvScoreReward` (`msg.Reward`) | S→C | `1106/2` | catch_match | SCHEMA | `cs/catch_match/catch_match.proto` |
| `1107/1` | `equip.wearEquips` (`equip.Up_WearEquips`) | C→S | `1107/1` | equip | SCHEMA | `cs/equip/equip.proto` |
| `1107/1` | `equip.wearEquips` (`msg.CostReward`) | S→C | `1107/1` | equip | SCHEMA | `cs/equip/equip.proto` |
| `1107/2` | `equip.recycleOneKeyEquips` (`msg.Empty`) | C→S | `1107/2` | equip | SCHEMA | `cs/equip/equip.proto` |
| `1107/2` | `equip.recycleOneKeyEquips` (`msg.CostReward`) | S→C | `1107/2` | equip | SCHEMA | `cs/equip/equip.proto` |
| `1107/3` | `equip.forgeAndWear` (`uint32`) | C→S | `1107/3` | equip | SCHEMA | `cs/equip/equip.proto` |
| `1107/3` | `equip.forgeAndWear` (`msg.CostReward`) | S→C | `1107/3` | equip | SCHEMA | `cs/equip/equip.proto` |
| `1108/1` | `puzzle_match.startMatch` (`uint32`) | C→S | `1108/1` | puzzle_match | SCHEMA | `cs/puzzle_match/puzzle_match.proto` |
| `1108/1` | `puzzle_match.startMatch` (`puzzle_match.Dn_Team`) | S→C | `1108/1` | puzzle_match | SCHEMA | `cs/puzzle_match/puzzle_match.proto` |
| `1108/2` | `puzzle_match.quit` (`uint32`) | C→S | `1108/2` | puzzle_match | SCHEMA | `cs/puzzle_match/puzzle_match.proto` |
| `1108/2` | `puzzle_match.quit` (`msg.Empty`) | S→C | `1108/2` | puzzle_match | SCHEMA | `cs/puzzle_match/puzzle_match.proto` |
| `1108/3` | `puzzle_match.lastTeam` (`uint32`) | C→S | `1108/3` | puzzle_match | SCHEMA | `cs/puzzle_match/puzzle_match.proto` |
| `1108/3` | `puzzle_match.lastTeam` (`puzzle_match.Dn_LastTeam`) | S→C | `1108/3` | puzzle_match | SCHEMA | `cs/puzzle_match/puzzle_match.proto` |
| `1109/1` | `disaster.openPanel` (`msg.Empty`) | C→S | `1109/1` | disaster | SCHEMA | `cs/disaster/disaster.proto` |
| `1109/1` | `disaster.openPanel` (`disaster.Dn_OpenPanel`) | S→C | `1109/1` | disaster | SCHEMA | `cs/disaster/disaster.proto` |
| `1109/2` | `disaster.autoBattle` (`cs_common.Up_AutoBattle`) | C→S | `1109/2` | disaster | SCHEMA | `cs/disaster/disaster.proto` |
| `1109/2` | `disaster.autoBattle` (`disaster.Dn_AutoBattle`) | S→C | `1109/2` | disaster | SCHEMA | `cs/disaster/disaster.proto` |
| `1109/3` | `disaster.buyTickets` (`uint32`) | C→S | `1109/3` | disaster | SCHEMA | `cs/disaster/disaster.proto` |
| `1109/3` | `disaster.buyTickets` (`disaster.Dn_BuyTickets`) | S→C | `1109/3` | disaster | SCHEMA | `cs/disaster/disaster.proto` |
| `1109/4` | `disaster.queryUserInfo` (`int64`) | C→S | `1109/4` | disaster | SCHEMA | `cs/disaster/disaster.proto` |
| `1109/4` | `disaster.queryUserInfo` (`disaster.Dn_QueryUserInfo`) | S→C | `1109/4` | disaster | SCHEMA | `cs/disaster/disaster.proto` |
| `1109/5` | `disaster.overwhelmBoss` (`uint32`) | C→S | `1109/5` | disaster | SCHEMA | `cs/disaster/disaster.proto` |
| `1109/5` | `disaster.overwhelmBoss` (`disaster.Dn_OverwhelmBoss`) | S→C | `1109/5` | disaster | SCHEMA | `cs/disaster/disaster.proto` |
| `1110/1` | `guild_hunt_rally.openPanel` (`msg.Empty`) | C→S | `1110/1` | guild_hunt_rally | DECODED | `cs/guild_hunt_rally/guild_hunt_rally.proto`; decoded: yes |
| `1110/1` | `guild_hunt_rally.openPanel` (`guild_hunt_rally.Dn_OpenPanel`) | S→C | `1110/1` | guild_hunt_rally | DECODED | `cs/guild_hunt_rally/guild_hunt_rally.proto`; decoded: yes |
| `1110/2` | `guild_hunt_rally.exitPanel` (`msg.Empty`) | C→S | `1110/2` | guild_hunt_rally | DECODED | `cs/guild_hunt_rally/guild_hunt_rally.proto`; decoded: yes |
| `1110/2` | `guild_hunt_rally.exitPanel` (`msg.Empty`) | S→C | `1110/2` | guild_hunt_rally | DECODED | `cs/guild_hunt_rally/guild_hunt_rally.proto`; decoded: yes |
| `1110/3` | `guild_hunt_rally.setFormation` (`msg.FormationTeam`) | C→S | `1110/3` | guild_hunt_rally | DECODED | `cs/guild_hunt_rally/guild_hunt_rally.proto`; decoded: yes |
| `1110/3` | `guild_hunt_rally.setFormation` (`msg.Empty`) | S→C | `1110/3` | guild_hunt_rally | DECODED | `cs/guild_hunt_rally/guild_hunt_rally.proto`; decoded: yes |
| `1110/4` | `guild_hunt_rally.startRally` (`msg.Empty`) | C→S | `1110/4` | guild_hunt_rally | DECODED | `cs/guild_hunt_rally/guild_hunt_rally.proto`; decoded: yes |
| `1110/4` | `guild_hunt_rally.startRally` (`guild_hunt_rally.Dn_StartRally`) | S→C | `1110/4` | guild_hunt_rally | DECODED | `cs/guild_hunt_rally/guild_hunt_rally.proto`; decoded: yes |
| `1110/5` | `guild_hunt_rally.joinRally` (`uint32`) | C→S | `1110/5` | guild_hunt_rally | SCHEMA | `cs/guild_hunt_rally/guild_hunt_rally.proto` |
| `1110/5` | `guild_hunt_rally.joinRally` (`guild_hunt_rally.Dn_JoinRally`) | S→C | `1110/5` | guild_hunt_rally | SCHEMA | `cs/guild_hunt_rally/guild_hunt_rally.proto` |
| `1110/6` | `guild_hunt_rally.openRecordPanel` (`msg.Empty`) | C→S | `1110/6` | guild_hunt_rally | SCHEMA | `cs/guild_hunt_rally/guild_hunt_rally.proto` |
| `1110/6` | `guild_hunt_rally.openRecordPanel` (`guild_hunt_rally.Dn_OpenRecordPanel`) | S→C | `1110/6` | guild_hunt_rally | SCHEMA | `cs/guild_hunt_rally/guild_hunt_rally.proto` |
| `1110/7` | `guild_hunt_rally.recvReward` (`guild_hunt_rally.Up_RecvReward`) | C→S | `1110/7` | guild_hunt_rally | DECODED | `cs/guild_hunt_rally/guild_hunt_rally.proto`; decoded: yes |
| `1110/7` | `guild_hunt_rally.recvReward` (`msg.Reward`) | S→C | `1110/7` | guild_hunt_rally | DECODED | `cs/guild_hunt_rally/guild_hunt_rally.proto`; decoded: yes |
| `1110/8` | `guild_hunt_rally.recvPointReward` (`msg.Empty`) | C→S | `1110/8` | guild_hunt_rally | SCHEMA | `cs/guild_hunt_rally/guild_hunt_rally.proto` |
| `1110/8` | `guild_hunt_rally.recvPointReward` (`msg.Reward`) | S→C | `1110/8` | guild_hunt_rally | SCHEMA | `cs/guild_hunt_rally/guild_hunt_rally.proto` |
| `1111/1` | `tournament.openPanel` (`msg.Empty`) | C→S | `1111/1` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/1` | `tournament.openPanel` (`tournament.Dn_OpenPanel`) | S→C | `1111/1` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/2` | `tournament.startMatch` (`uint32`) | C→S | `1111/2` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/2` | `tournament.startMatch` (`tournament.Dn_StartMatch`) | S→C | `1111/2` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/3` | `tournament.endMatch` (`msg.Empty`) | C→S | `1111/3` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/3` | `tournament.endMatch` (`tournament.Dn_EndMatch`) | S→C | `1111/3` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/4` | `tournament.startBattle` (`cs_common.Up_StartBattle`) | C→S | `1111/4` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/4` | `tournament.startBattle` (`tournament.Dn_StartBattle`) | S→C | `1111/4` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/5` | `tournament.endBattle` (`cs_common.Up_EndBattle`) | C→S | `1111/5` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/5` | `tournament.endBattle` (`tournament.Dn_EndBattle`) | S→C | `1111/5` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/6` | `tournament.continueMatch` (`msg.Empty`) | C→S | `1111/6` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/6` | `tournament.continueMatch` (`msg.Empty`) | S→C | `1111/6` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/7` | `tournament.newbieStartBattle` (`cs_common.Up_StartBattle`) | C→S | `1111/7` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/7` | `tournament.newbieStartBattle` (`cs_common.Dn_StartBattle`) | S→C | `1111/7` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/8` | `tournament.newbieEndBattle` (`cs_common.Up_EndBattle`) | C→S | `1111/8` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/8` | `tournament.newbieEndBattle` (`tournament.Dn_NewbieEndBattle`) | S→C | `1111/8` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/9` | `tournament.updateTrackQuestID` (`tournament.Up_UpdateTrackQuestID`) | C→S | `1111/9` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1111/9` | `tournament.updateTrackQuestID` (`msg.Empty`) | S→C | `1111/9` | tournament | SCHEMA | `cs/tournament/tournament.proto` |
| `1112/1` | `rank.openPanel` (`cs_common.Up_RankOpenPanel`) | C→S | `1112/1` | rank | DECODED | `cs/rank/rank.proto`; decoded: yes |
| `1112/1` | `rank.openPanel` (`cs_common.Dn_RankOpenPanel`) | S→C | `1112/1` | rank | DECODED | `cs/rank/rank.proto`; decoded: yes |
| `1112/2` | `rank.scroll` (`rank.Up_Scroll`) | C→S | `1112/2` | rank | DECODED | `cs/rank/rank.proto`; decoded: yes |
| `1112/2` | `rank.scroll` (`cs_common.Dn_Scroll`) | S→C | `1112/2` | rank | DECODED | `cs/rank/rank.proto`; decoded: yes |
| `1112/3` | `rank.queryRankSummaryList` (`rank.Up_QueryRankSummaryList`) | C→S | `1112/3` | rank | SCHEMA | `cs/rank/rank.proto` |
| `1112/3` | `rank.queryRankSummaryList` (`rank.Dn_QueryRankSummaryList`) | S→C | `1112/3` | rank | SCHEMA | `cs/rank/rank.proto` |
| `1112/4` | `rank.getTopUSummaries` (`rank.Up_GetTopUSummaries`) | C→S | `1112/4` | rank | DECODED | `cs/rank/rank.proto`; decoded: yes |
| `1112/4` | `rank.getTopUSummaries` (`rank.Dn_GetTopUSummaries`) | S→C | `1112/4` | rank | DECODED | `cs/rank/rank.proto`; decoded: yes |
| `1112/5` | `rank.openMemberPanel` (`cs_common.Up_RankOpenPanel`) | C→S | `1112/5` | rank | SCHEMA | `cs/rank/rank.proto` |
| `1112/5` | `rank.openMemberPanel` (`cs_common.Dn_RankOpenPanel`) | S→C | `1112/5` | rank | SCHEMA | `cs/rank/rank.proto` |
| `1112/6` | `rank.querySelf` (`cs_common.Up_RankQuerySelf`) | C→S | `1112/6` | rank | SCHEMA | `cs/rank/rank.proto` |
| `1112/6` | `rank.querySelf` (`cs_common.Dn_RankQuerySelf`) | S→C | `1112/6` | rank | SCHEMA | `cs/rank/rank.proto` |
| `1113/1` | `draft.search` (`msg.Empty`) | C→S | `1113/1` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/1` | `draft.search` (`msg.Empty`) | S→C | `1113/1` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/2` | `draft.prePick` (`uint32`) | C→S | `1113/2` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/2` | `draft.prePick` (`msg.Empty`) | S→C | `1113/2` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/3` | `draft.pick` (`uint32`) | C→S | `1113/3` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/3` | `draft.pick` (`msg.Empty`) | S→C | `1113/3` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/4` | `draft.setFormation` (`draft.Up_SetFormation`) | C→S | `1113/4` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/4` | `draft.setFormation` (`msg.Empty`) | S→C | `1113/4` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/5` | `draft.sendEmoji` (`draft.Up_SendEmoji`) | C→S | `1113/5` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/5` | `draft.sendEmoji` (`msg.Empty`) | S→C | `1113/5` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/6` | `draft.openPanel` (`msg.Empty`) | C→S | `1113/6` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/6` | `draft.openPanel` (`draft.Dn_OpenPanel`) | S→C | `1113/6` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/7` | `draft.banHero` (`uint32`) | C→S | `1113/7` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/7` | `draft.banHero` (`msg.Empty`) | S→C | `1113/7` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/11` | `draft.watch` (`msg.Empty`) | C→S | `1113/11` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/11` | `draft.watch` (`msg.Empty`) | S→C | `1113/11` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/12` | `draft.bet` (`draft.Up_Bet`) | C→S | `1113/12` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/12` | `draft.bet` (`msg.Empty`) | S→C | `1113/12` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/13` | `draft.exit` (`msg.Empty`) | C→S | `1113/13` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/13` | `draft.exit` (`msg.Empty`) | S→C | `1113/13` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/22` | `draft.invitePlayer` (`int64`) | C→S | `1113/22` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/22` | `draft.invitePlayer` (`msg.Empty`) | S→C | `1113/22` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/23` | `draft.acceptInvite` (`int64`) | C→S | `1113/23` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/23` | `draft.acceptInvite` (`msg.Empty`) | S→C | `1113/23` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/25` | `draft.watchInvite` (`int64`) | C→S | `1113/25` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/25` | `draft.watchInvite` (`msg.Empty`) | S→C | `1113/25` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/26` | `draft.inviteChannel` (`enumx.ChatChannelType`) | C→S | `1113/26` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/26` | `draft.inviteChannel` (`msg.Empty`) | S→C | `1113/26` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/27` | `draft.inviteWatchChannel` (`enumx.ChatChannelType`) | C→S | `1113/27` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1113/27` | `draft.inviteWatchChannel` (`msg.Empty`) | S→C | `1113/27` | draft | SCHEMA | `cs/draft/draft.proto` |
| `1114/1` | `ep_equip.wearEquips` (`ep_equip.Up_WearEquips`) | C→S | `1114/1` | ep_equip | SCHEMA | `cs/ep_equip/ep_equip.proto` |
| `1114/1` | `ep_equip.wearEquips` (`msg.CostReward`) | S→C | `1114/1` | ep_equip | SCHEMA | `cs/ep_equip/ep_equip.proto` |
| `1114/2` | `ep_equip.recycleOneKeyEquips` (`msg.Empty`) | C→S | `1114/2` | ep_equip | SCHEMA | `cs/ep_equip/ep_equip.proto` |
| `1114/2` | `ep_equip.recycleOneKeyEquips` (`msg.CostReward`) | S→C | `1114/2` | ep_equip | SCHEMA | `cs/ep_equip/ep_equip.proto` |
| `1114/3` | `ep_equip.forgeAndWear` (`uint32`) | C→S | `1114/3` | ep_equip | SCHEMA | `cs/ep_equip/ep_equip.proto` |
| `1114/3` | `ep_equip.forgeAndWear` (`msg.CostReward`) | S→C | `1114/3` | ep_equip | SCHEMA | `cs/ep_equip/ep_equip.proto` |
| `1115/1` | `gratitude.sendRequest` (`gratitude.Up_SendRequest`) | C→S | `1115/1` | gratitude | SCHEMA | `cs/gratitude/gratitude.proto` |
| `1115/1` | `gratitude.sendRequest` (`msg.Empty`) | S→C | `1115/1` | gratitude | SCHEMA | `cs/gratitude/gratitude.proto` |
| `1115/2` | `gratitude.queryRequest` (`gratitude.Up_QueryRequest`) | C→S | `1115/2` | gratitude | SCHEMA | `cs/gratitude/gratitude.proto` |
| `1115/2` | `gratitude.queryRequest` (`gratitude.Dn_QueryRequest`) | S→C | `1115/2` | gratitude | SCHEMA | `cs/gratitude/gratitude.proto` |
| `1115/3` | `gratitude.queryGratitudeEntry` (`uint32`) | C→S | `1115/3` | gratitude | SCHEMA | `cs/gratitude/gratitude.proto` |
| `1115/3` | `gratitude.queryGratitudeEntry` (`gratitude.Dn_QueryGratitudeEntry`) | S→C | `1115/3` | gratitude | SCHEMA | `cs/gratitude/gratitude.proto` |
| `1115/4` | `gratitude.like` (`uint32`) | C→S | `1115/4` | gratitude | SCHEMA | `cs/gratitude/gratitude.proto` |
| `1115/4` | `gratitude.like` (`msg.Empty`) | S→C | `1115/4` | gratitude | SCHEMA | `cs/gratitude/gratitude.proto` |
| `1115/5` | `gratitude.donate` (`uint32`) | C→S | `1115/5` | gratitude | SCHEMA | `cs/gratitude/gratitude.proto` |
| `1115/5` | `gratitude.donate` (`msg.CD`) | S→C | `1115/5` | gratitude | SCHEMA | `cs/gratitude/gratitude.proto` |
| `1116/1` | `share_lineup.topX` (`share_lineup.Up_Key`) | C→S | `1116/1` | share_lineup | DECODED | `cs/share_lineup/share_lineup.proto`; decoded: yes |
| `1116/1` | `share_lineup.topX` (`share_lineup.Dn_Lineup`) | S→C | `1116/1` | share_lineup | DECODED | `cs/share_lineup/share_lineup.proto`; decoded: yes |
| `1116/2` | `share_lineup.queryLineup` (`share_lineup.Up_QueryLineup`) | C→S | `1116/2` | share_lineup | DECODED | `cs/share_lineup/share_lineup.proto`; decoded: yes |
| `1116/2` | `share_lineup.queryLineup` (`share_lineup.Dn_QueryLineup`) | S→C | `1116/2` | share_lineup | DECODED | `cs/share_lineup/share_lineup.proto`; decoded: yes |
| `1116/3` | `share_lineup.share` (`share_lineup.Up_Share`) | C→S | `1116/3` | share_lineup | SCHEMA | `cs/share_lineup/share_lineup.proto` |
| `1116/3` | `share_lineup.share` (`msg.SelfShareLineup`) | S→C | `1116/3` | share_lineup | SCHEMA | `cs/share_lineup/share_lineup.proto` |
| `1116/4` | `share_lineup.cancel` (`share_lineup.Up_Key`) | C→S | `1116/4` | share_lineup | SCHEMA | `cs/share_lineup/share_lineup.proto` |
| `1116/4` | `share_lineup.cancel` (`msg.Empty`) | S→C | `1116/4` | share_lineup | SCHEMA | `cs/share_lineup/share_lineup.proto` |
| `1116/5` | `share_lineup.queryHistory` (`share_lineup.Up_Key`) | C→S | `1116/5` | share_lineup | SCHEMA | `cs/share_lineup/share_lineup.proto` |
| `1116/5` | `share_lineup.queryHistory` (`share_lineup.Dn_SelfShareHistory`) | S→C | `1116/5` | share_lineup | SCHEMA | `cs/share_lineup/share_lineup.proto` |
| `1116/6` | `share_lineup.queryByUIDs` (`share_lineup.Up_QueryByUIDs`) | C→S | `1116/6` | share_lineup | DECODED | `cs/share_lineup/share_lineup.proto`; decoded: yes |
| `1116/6` | `share_lineup.queryByUIDs` (`share_lineup.Dn_Lineup`) | S→C | `1116/6` | share_lineup | DECODED | `cs/share_lineup/share_lineup.proto`; decoded: yes |
| `1117/1` | `dungeon.openPanel` (`uint32`) | C→S | `1117/1` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/1` | `dungeon.openPanel` (`dungeon.Dn_OpenPanel`) | S→C | `1117/1` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/2` | `dungeon.create` (`dungeon.Up_Create`) | C→S | `1117/2` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/2` | `dungeon.create` (`dungeon.Dn_Dungeon`) | S→C | `1117/2` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/3` | `dungeon.query` (`uint32`) | C→S | `1117/3` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/3` | `dungeon.query` (`dungeon.Dn_Dungeon`) | S→C | `1117/3` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/4` | `dungeon.enter` (`uint32`) | C→S | `1117/4` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/4` | `dungeon.enter` (`msg.MapLocx`) | S→C | `1117/4` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/5` | `dungeon.finish` (`uint32`) | C→S | `1117/5` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/5` | `dungeon.finish` (`msg.MapLocx`) | S→C | `1117/5` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/6` | `dungeon.chooseTeam` (`uint32`) | C→S | `1117/6` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/6` | `dungeon.chooseTeam` (`msg.Empty`) | S→C | `1117/6` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/7` | `dungeon.useStaminaPotion` (`uint32`) | C→S | `1117/7` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/7` | `dungeon.useStaminaPotion` (`dungeon.Dn_UserStaminaPotion`) | S→C | `1117/7` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/8` | `dungeon.vacuityBossSetStamina` (`dungeon.Up_VacuityBossSetStamina`) | C→S | `1117/8` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/8` | `dungeon.vacuityBossSetStamina` (`dungeon.Dn_TeamStamina`) | S→C | `1117/8` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/9` | `dungeon.moveCutStamina` (`uint32`) | C→S | `1117/9` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/9` | `dungeon.moveCutStamina` (`dungeon.Dn_TeamStamina`) | S→C | `1117/9` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/10` | `dungeon.recvReward` (`uint32`) | C→S | `1117/10` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1117/10` | `dungeon.recvReward` (`msg.Empty`) | S→C | `1117/10` | dungeon | SCHEMA | `cs/dungeon/dungeon.proto` |
| `1118/1` | `mega_boss.openPanel` (`uint32`) | C→S | `1118/1` | mega_boss | DECODED | `cs/mega_boss/mega_boss.proto`; decoded: yes |
| `1118/1` | `mega_boss.openPanel` (`mega_boss.Dn_OpenPanel`) | S→C | `1118/1` | mega_boss | DECODED | `cs/mega_boss/mega_boss.proto`; decoded: yes |
| `1118/2` | `mega_boss.autoBattle` (`cs_common.Up_AutoBattle`) | C→S | `1118/2` | mega_boss | DECODED | `cs/mega_boss/mega_boss.proto`; decoded: yes |
| `1118/2` | `mega_boss.autoBattle` (`mega_boss.Dn_AutoBattle`) | S→C | `1118/2` | mega_boss | DECODED | `cs/mega_boss/mega_boss.proto`; decoded: yes |
| `1118/3` | `mega_boss.loadBossHp` (`mega_boss.Up_LoadBossHp`) | C→S | `1118/3` | mega_boss | DECODED | `cs/mega_boss/mega_boss.proto`; decoded: yes |
| `1118/3` | `mega_boss.loadBossHp` (`mega_boss.Dn_LoadBossHp`) | S→C | `1118/3` | mega_boss | DECODED | `cs/mega_boss/mega_boss.proto`; decoded: yes |
| `1118/4` | `mega_boss.recvReward` (`uint32`) | C→S | `1118/4` | mega_boss | SCHEMA | `cs/mega_boss/mega_boss.proto` |
| `1118/4` | `mega_boss.recvReward` (`mega_boss.Dn_RecvReward`) | S→C | `1118/4` | mega_boss | SCHEMA | `cs/mega_boss/mega_boss.proto` |
| `1118/5` | `mega_boss.showKilled` (`uint32`) | C→S | `1118/5` | mega_boss | SCHEMA | `cs/mega_boss/mega_boss.proto` |
| `1118/5` | `mega_boss.showKilled` (`msg.Empty`) | S→C | `1118/5` | mega_boss | SCHEMA | `cs/mega_boss/mega_boss.proto` |
| `1118/6` | `mega_boss.recvCompensationReward` (`uint32`) | C→S | `1118/6` | mega_boss | SCHEMA | `cs/mega_boss/mega_boss.proto` |
| `1118/6` | `mega_boss.recvCompensationReward` (`mega_boss.Dn_RecvCompensationReward`) | S→C | `1118/6` | mega_boss | SCHEMA | `cs/mega_boss/mega_boss.proto` |
| `1118/7` | `mega_boss.buyTickets` (`msg.Empty`) | C→S | `1118/7` | mega_boss | SCHEMA | `cs/mega_boss/mega_boss.proto` |
| `1118/7` | `mega_boss.buyTickets` (`mega_boss.Dn_BuyTickets`) | S→C | `1118/7` | mega_boss | SCHEMA | `cs/mega_boss/mega_boss.proto` |
| `1119/1` | `mix.translate` (`mix.Up_Translate`) | C→S | `1119/1` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/1` | `mix.translate` (`string`) | S→C | `1119/1` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/2` | `mix.queryVersions` (`msg.Empty`) | C→S | `1119/2` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/2` | `mix.queryVersions` (`mix.Dn_QueryVersions`) | S→C | `1119/2` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/3` | `mix.updateBind` (`msg.Empty`) | C→S | `1119/3` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/3` | `mix.updateBind` (`msg.Empty`) | S→C | `1119/3` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/4` | `mix.recycleOneKeyAssets` (`mix.Up_RecycleOneKeyAsset`) | C→S | `1119/4` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/4` | `mix.recycleOneKeyAssets` (`msg.CostReward`) | S→C | `1119/4` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/5` | `mix.recvPreDownloadReward` (`uint32`) | C→S | `1119/5` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/5` | `mix.recvPreDownloadReward` (`msg.Reward`) | S→C | `1119/5` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/6` | `mix.queryPrivateDomain` (`msg.Empty`) | C→S | `1119/6` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/6` | `mix.queryPrivateDomain` (`mix.Dn_QueryPrivateDomain`) | S→C | `1119/6` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/7` | `mix.recvConnectPrivateDomainReward` (`msg.Empty`) | C→S | `1119/7` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/7` | `mix.recvConnectPrivateDomainReward` (`msg.Reward`) | S→C | `1119/7` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/8` | `mix.updateClientRemind` (`mix.Up_ClientRemind`) | C→S | `1119/8` | mix | DECODED | `cs/mix/mix.proto`; decoded: yes |
| `1119/8` | `mix.updateClientRemind` (`msg.Empty`) | S→C | `1119/8` | mix | DECODED | `cs/mix/mix.proto`; decoded: yes |
| `1119/9` | `mix.whisper` (`mix.Up_Whisper`) | C→S | `1119/9` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/9` | `mix.whisper` (`msg.CD`) | S→C | `1119/9` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/10` | `mix.queryFAUURL` (`mix.Up_QueryFAUURL`) | C→S | `1119/10` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/10` | `mix.queryFAUURL` (`mix.Dn_QueryFAUURL`) | S→C | `1119/10` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/11` | `mix.queryTransferCode` (`msg.Empty`) | C→S | `1119/11` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/11` | `mix.queryTransferCode` (`string`) | S→C | `1119/11` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/12` | `mix.queryTransferCodeRoles` (`string`) | C→S | `1119/12` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/12` | `mix.queryTransferCodeRoles` (`mix.Dn_UseTransferCode`) | S→C | `1119/12` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/13` | `mix.useTransferCode` (`string`) | C→S | `1119/13` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/13` | `mix.useTransferCode` (`msg.Empty`) | S→C | `1119/13` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/14` | `mix.setWhisper` (`mix.Up_SetWhisper`) | C→S | `1119/14` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/14` | `mix.setWhisper` (`msg.Empty`) | S→C | `1119/14` | mix | SCHEMA | `cs/mix/mix.proto` |
| `1119/15` | `mix.callScript` (`int64`) | C→S | `1119/15` | mix | SCHEMA | `cs/mix/mix.proto` (hot update 1463096 only) |
| `1119/15` | `mix.callScript` (`string`) | S→C | `1119/15` | mix | SCHEMA | `cs/mix/mix.proto` (hot update 1463096 only) |
| `1120/1` | `team.openTeam` (`msg.Empty`) | C→S | `1120/1` | team | SCHEMA | `cs/team/team.proto` |
| `1120/1` | `team.openTeam` (`cs_common.Dn_TeamInfo`) | S→C | `1120/1` | team | SCHEMA | `cs/team/team.proto` |
| `1120/2` | `team.createTeam` (`team.Up_CreateTeam`) | C→S | `1120/2` | team | SCHEMA | `cs/team/team.proto` |
| `1120/2` | `team.createTeam` (`cs_common.Dn_TeamInfo`) | S→C | `1120/2` | team | SCHEMA | `cs/team/team.proto` |
| `1120/3` | `team.enterTeam` (`int64`) | C→S | `1120/3` | team | SCHEMA | `cs/team/team.proto` |
| `1120/3` | `team.enterTeam` (`msg.Empty`) | S→C | `1120/3` | team | SCHEMA | `cs/team/team.proto` |
| `1120/4` | `team.leaveTeam` (`msg.Empty`) | C→S | `1120/4` | team | SCHEMA | `cs/team/team.proto` |
| `1120/4` | `team.leaveTeam` (`msg.Empty`) | S→C | `1120/4` | team | SCHEMA | `cs/team/team.proto` |
| `1120/5` | `team.kick` (`int64`) | C→S | `1120/5` | team | SCHEMA | `cs/team/team.proto` |
| `1120/5` | `team.kick` (`msg.Empty`) | S→C | `1120/5` | team | SCHEMA | `cs/team/team.proto` |
| `1120/6` | `team.ready` (`msg.Empty`) | C→S | `1120/6` | team | SCHEMA | `cs/team/team.proto` |
| `1120/6` | `team.ready` (`msg.Empty`) | S→C | `1120/6` | team | SCHEMA | `cs/team/team.proto` |
| `1120/7` | `team.unReady` (`msg.Empty`) | C→S | `1120/7` | team | SCHEMA | `cs/team/team.proto` |
| `1120/7` | `team.unReady` (`msg.Empty`) | S→C | `1120/7` | team | SCHEMA | `cs/team/team.proto` |
| `1120/8` | `team.reportIMMsg` (`team.Up_ReportIMMsg`) | C→S | `1120/8` | team | SCHEMA | `cs/team/team.proto` |
| `1120/8` | `team.reportIMMsg` (`msg.Empty`) | S→C | `1120/8` | team | SCHEMA | `cs/team/team.proto` |
| `1120/9` | `team.queryLastPartners` (`msg.Empty`) | C→S | `1120/9` | team | SCHEMA | `cs/team/team.proto` |
| `1120/9` | `team.queryLastPartners` (`team.Dn_QueryLastPartners`) | S→C | `1120/9` | team | SCHEMA | `cs/team/team.proto` |
| `1120/10` | `team.chooseDifficult` (`uint32`) | C→S | `1120/10` | team | SCHEMA | `cs/team/team.proto` |
| `1120/10` | `team.chooseDifficult` (`msg.Empty`) | S→C | `1120/10` | team | SCHEMA | `cs/team/team.proto` |
| `1120/11` | `team.searchEnterTeam` (`team.Up_SearchEnterTeam`) | C→S | `1120/11` | team | SCHEMA | `cs/team/team.proto` |
| `1120/11` | `team.searchEnterTeam` (`cs_common.Dn_TeamInfo`) | S→C | `1120/11` | team | SCHEMA | `cs/team/team.proto` |
| `1120/12` | `team.setAutoMatch` (`bool`) | C→S | `1120/12` | team | SCHEMA | `cs/team/team.proto` |
| `1120/12` | `team.setAutoMatch` (`cs_common.Dn_TeamInfo`) | S→C | `1120/12` | team | SCHEMA | `cs/team/team.proto` |
| `1121/1` | `dance_party.doBehaviour` (`uint32`) | C→S | `1121/1` | dance_party | SCHEMA | `cs/dance_party/dance_party.proto` |
| `1121/1` | `dance_party.doBehaviour` (`dance_party.Dn_Behaviour`) | S→C | `1121/1` | dance_party | SCHEMA | `cs/dance_party/dance_party.proto` |
| `1121/2` | `dance_party.recvReward` (`uint32`) | C→S | `1121/2` | dance_party | SCHEMA | `cs/dance_party/dance_party.proto` |
| `1121/2` | `dance_party.recvReward` (`dance_party.Dn_RecvReward`) | S→C | `1121/2` | dance_party | SCHEMA | `cs/dance_party/dance_party.proto` |
| `1121/3` | `dance_party.flyPlane` (`dance_party.Up_FlyPlane`) | C→S | `1121/3` | dance_party | SCHEMA | `cs/dance_party/dance_party.proto` |
| `1121/3` | `dance_party.flyPlane` (`dance_party.Dn_FlyPlane`) | S→C | `1121/3` | dance_party | SCHEMA | `cs/dance_party/dance_party.proto` |
| `1121/4` | `dance_party.recvPlaneBonus` (`dance_party.Up_RecvPlaneBonus`) | C→S | `1121/4` | dance_party | SCHEMA | `cs/dance_party/dance_party.proto` |
| `1121/4` | `dance_party.recvPlaneBonus` (`dance_party.Dn_RecvPlaneBonus`) | S→C | `1121/4` | dance_party | SCHEMA | `cs/dance_party/dance_party.proto` |
| `1121/5` | `dance_party.sendDanmaku` (`uint32`) | C→S | `1121/5` | dance_party | SCHEMA | `cs/dance_party/dance_party.proto` |
| `1121/5` | `dance_party.sendDanmaku` (`dance_party.Dn_Danmaku`) | S→C | `1121/5` | dance_party | SCHEMA | `cs/dance_party/dance_party.proto` |
| `1121/6` | `dance_party.quit` (`msg.Empty`) | C→S | `1121/6` | dance_party | SCHEMA | `cs/dance_party/dance_party.proto` |
| `1121/6` | `dance_party.quit` (`msg.Empty`) | S→C | `1121/6` | dance_party | SCHEMA | `cs/dance_party/dance_party.proto` |
| `1122/1` | `card_game.start` (`card_game.Up_Start`) | C→S | `1122/1` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1122/1` | `card_game.start` (`msg.Empty`) | S→C | `1122/1` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1122/2` | `card_game.query` (`card_game.Up_Query`) | C→S | `1122/2` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1122/2` | `card_game.query` (`card_game.Dn_CardGame`) | S→C | `1122/2` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1122/11` | `card_game.cardRemovePlay` (`msg.CardGameCard`) | C→S | `1122/11` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1122/11` | `card_game.cardRemovePlay` (`msg.Empty`) | S→C | `1122/11` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1122/12` | `card_game.cardRemoveDraw` (`msg.Empty`) | C→S | `1122/12` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1122/12` | `card_game.cardRemoveDraw` (`msg.Empty`) | S→C | `1122/12` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1122/13` | `card_game.cardRemoveLying` (`msg.CardGameCard`) | C→S | `1122/13` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1122/13` | `card_game.cardRemoveLying` (`msg.Empty`) | S→C | `1122/13` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1122/14` | `card_game.cardRemoveDoubt` (`msg.Empty`) | C→S | `1122/14` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1122/14` | `card_game.cardRemoveDoubt` (`msg.Empty`) | S→C | `1122/14` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1122/15` | `card_game.cardRemoveBelieve` (`msg.Empty`) | C→S | `1122/15` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1122/15` | `card_game.cardRemoveBelieve` (`msg.Empty`) | S→C | `1122/15` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1122/16` | `card_game.cardRemoveCheat` (`card_game.Up_CardRemoveCheat`) | C→S | `1122/16` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1122/16` | `card_game.cardRemoveCheat` (`card_game.Dn_CardRemoveCheat`) | S→C | `1122/16` | card_game | SCHEMA | `cs/card_game/card_game.proto` |
| `1123/1` | `homestead_envelope.rollEnvelope` (`homestead_envelope.Up_Envelope`) | C→S | `1123/1` | homestead_envelope | SCHEMA | `cs/homestead_envelope/homestead_envelope.proto` |
| `1123/1` | `homestead_envelope.rollEnvelope` (`homestead_envelope.Dn_RollEnvelope`) | S→C | `1123/1` | homestead_envelope | SCHEMA | `cs/homestead_envelope/homestead_envelope.proto` |
| `1123/2` | `homestead_envelope.accEnvelope` (`homestead_envelope.Up_Envelope`) | C→S | `1123/2` | homestead_envelope | SCHEMA | `cs/homestead_envelope/homestead_envelope.proto` |
| `1123/2` | `homestead_envelope.accEnvelope` (`homestead_envelope.Dn_AccEnvelope`) | S→C | `1123/2` | homestead_envelope | SCHEMA | `cs/homestead_envelope/homestead_envelope.proto` |
| `1123/3` | `homestead_envelope.queryEnvelopes` (`msg.Empty`) | C→S | `1123/3` | homestead_envelope | SCHEMA | `cs/homestead_envelope/homestead_envelope.proto` |
| `1123/3` | `homestead_envelope.queryEnvelopes` (`homestead_envelope.Dn_HSEnvelope`) | S→C | `1123/3` | homestead_envelope | SCHEMA | `cs/homestead_envelope/homestead_envelope.proto` |
| `1124/1` | `boss_rush.openPanel` (`uint32`) | C→S | `1124/1` | boss_rush | SCHEMA | `cs/boss_rush/boss_rush.proto` |
| `1124/1` | `boss_rush.openPanel` (`boss_rush.Dn_OpenPanel`) | S→C | `1124/1` | boss_rush | SCHEMA | `cs/boss_rush/boss_rush.proto` |
| `1124/2` | `boss_rush.recvReward` (`uint32`) | C→S | `1124/2` | boss_rush | SCHEMA | `cs/boss_rush/boss_rush.proto` |
| `1124/2` | `boss_rush.recvReward` (`boss_rush.Dn_RecvReward`) | S→C | `1124/2` | boss_rush | SCHEMA | `cs/boss_rush/boss_rush.proto` |
| `1124/3` | `boss_rush.buyTickets` (`uint32`) | C→S | `1124/3` | boss_rush | SCHEMA | `cs/boss_rush/boss_rush.proto` |
| `1124/3` | `boss_rush.buyTickets` (`boss_rush.Dn_BuyTickets`) | S→C | `1124/3` | boss_rush | SCHEMA | `cs/boss_rush/boss_rush.proto` |
| `1124/4` | `boss_rush.autoBattle` (`cs_common.Up_AutoBattle`) | C→S | `1124/4` | boss_rush | SCHEMA | `cs/boss_rush/boss_rush.proto` |
| `1124/4` | `boss_rush.autoBattle` (`boss_rush.Dn_AutoBattle`) | S→C | `1124/4` | boss_rush | SCHEMA | `cs/boss_rush/boss_rush.proto` |
| `1125/1` | `magic_talent.unlock` (`magic_talent.Up_Unlock`) | C→S | `1125/1` | magic_talent | DECODED | `cs/magic_talent/magic_talent.proto`; decoded: yes |
| `1125/1` | `magic_talent.unlock` (`magic_talent.Dn_Unlock`) | S→C | `1125/1` | magic_talent | DECODED | `cs/magic_talent/magic_talent.proto`; decoded: yes |
| `1125/2` | `magic_talent.undo` (`uint32`) | C→S | `1125/2` | magic_talent | SCHEMA | `cs/magic_talent/magic_talent.proto` |
| `1125/2` | `magic_talent.undo` (`magic_talent.Dn_Undo`) | S→C | `1125/2` | magic_talent | SCHEMA | `cs/magic_talent/magic_talent.proto` |
| `1125/3` | `magic_talent.compose` (`enumx.MagicTalentAxisType`) | C→S | `1125/3` | magic_talent | SCHEMA | `cs/magic_talent/magic_talent.proto` |
| `1125/3` | `magic_talent.compose` (`magic_talent.Dn_Compose`) | S→C | `1125/3` | magic_talent | SCHEMA | `cs/magic_talent/magic_talent.proto` |
| `1126/1` | `return_invitation.openInvitePanel` (`msg.Empty`) | C→S | `1126/1` | return_invitation | SCHEMA | `cs/return_invitation/return_invitation.proto` |
| `1126/1` | `return_invitation.openInvitePanel` (`return_invitation.Dn_OpenInvitePanel`) | S→C | `1126/1` | return_invitation | SCHEMA | `cs/return_invitation/return_invitation.proto` |
| `1126/2` | `return_invitation.openBoundPanel` (`msg.Empty`) | C→S | `1126/2` | return_invitation | SCHEMA | `cs/return_invitation/return_invitation.proto` |
| `1126/2` | `return_invitation.openBoundPanel` (`return_invitation.Dn_OpenBoundPanel`) | S→C | `1126/2` | return_invitation | SCHEMA | `cs/return_invitation/return_invitation.proto` |
| `1126/3` | `return_invitation.invite` (`int64`) | C→S | `1126/3` | return_invitation | SCHEMA | `cs/return_invitation/return_invitation.proto` |
| `1126/3` | `return_invitation.invite` (`msg.Empty`) | S→C | `1126/3` | return_invitation | SCHEMA | `cs/return_invitation/return_invitation.proto` |
| `1126/4` | `return_invitation.boundCode` (`string`) | C→S | `1126/4` | return_invitation | SCHEMA | `cs/return_invitation/return_invitation.proto` |
| `1126/4` | `return_invitation.boundCode` (`msg.Reward`) | S→C | `1126/4` | return_invitation | SCHEMA | `cs/return_invitation/return_invitation.proto` |
| `1127/1` | `fish.startFishing` (`fish.Up_StartFishing`) | C→S | `1127/1` | fish | SCHEMA | `cs/fish/fish.proto` |
| `1127/1` | `fish.startFishing` (`fish.Dn_StartFishing`) | S→C | `1127/1` | fish | SCHEMA | `cs/fish/fish.proto` |
| `1127/2` | `fish.catchFish` (`fish.Up_CatchFish`) | C→S | `1127/2` | fish | SCHEMA | `cs/fish/fish.proto` |
| `1127/2` | `fish.catchFish` (`fish.Dn_CatchFish`) | S→C | `1127/2` | fish | SCHEMA | `cs/fish/fish.proto` |
| `1128/1` | `first_pass.openPanel` (`uint32`) | C→S | `1128/1` | first_pass | SCHEMA | `cs/first_pass/first_pass.proto` |
| `1128/1` | `first_pass.openPanel` (`first_pass.Dn_OpenPanel`) | S→C | `1128/1` | first_pass | SCHEMA | `cs/first_pass/first_pass.proto` |
| `1128/2` | `first_pass.recvReward` (`first_pass.Up_RecvReward`) | C→S | `1128/2` | first_pass | SCHEMA | `cs/first_pass/first_pass.proto` |
| `1128/2` | `first_pass.recvReward` (`first_pass.Dn_RecvReward`) | S→C | `1128/2` | first_pass | SCHEMA | `cs/first_pass/first_pass.proto` |
| `1129/1` | `dream_boss.openPanel` (`msg.Empty`) | C→S | `1129/1` | dream_boss | DECODED | `cs/dream_boss/dream_boss.proto`; decoded: yes |
| `1129/1` | `dream_boss.openPanel` (`dream_boss.Dn_OpenPanel`) | S→C | `1129/1` | dream_boss | DECODED | `cs/dream_boss/dream_boss.proto`; decoded: yes |
| `1129/2` | `dream_boss.autoBattle` (`cs_common.Up_AutoBattle`) | C→S | `1129/2` | dream_boss | DECODED | `cs/dream_boss/dream_boss.proto`; decoded: yes |
| `1129/2` | `dream_boss.autoBattle` (`dream_boss.Dn_AutoBattle`) | S→C | `1129/2` | dream_boss | DECODED | `cs/dream_boss/dream_boss.proto`; decoded: yes |
| `1129/3` | `dream_boss.recvLastRankReward` (`msg.Empty`) | C→S | `1129/3` | dream_boss | DECODED | `cs/dream_boss/dream_boss.proto`; decoded: yes |
| `1129/3` | `dream_boss.recvLastRankReward` (`dream_boss.Dn_RecvLastRankReward`) | S→C | `1129/3` | dream_boss | DECODED | `cs/dream_boss/dream_boss.proto`; decoded: yes |
| `1129/4` | `dream_boss.buyTickets` (`msg.Empty`) | C→S | `1129/4` | dream_boss | SCHEMA | `cs/dream_boss/dream_boss.proto` |
| `1129/4` | `dream_boss.buyTickets` (`dream_boss.Dn_BuyTickets`) | S→C | `1129/4` | dream_boss | SCHEMA | `cs/dream_boss/dream_boss.proto` |
| `1130/1` | `araid.move` (`cs_mapx.Up_Move`) | C→S | `1130/1` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/1` | `araid.move` (`cs_mapx.Dn_Move`) | S→C | `1130/1` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/2` | `araid.recvTreasure` (`cs_mapx.Up_RecvTreasure`) | C→S | `1130/2` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/2` | `araid.recvTreasure` (`cs_mapx.Dn_RecvTreasure`) | S→C | `1130/2` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/3` | `araid.bpClickObj` (`cs_mapx.Up_BpClickObj`) | C→S | `1130/3` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/3` | `araid.bpClickObj` (`cs_mapx.Dn_BpClickObj`) | S→C | `1130/3` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/4` | `araid.startWildMonsterBattle` (`cs_mapx.Up_StartWildMonsterBattle`) | C→S | `1130/4` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/4` | `araid.startWildMonsterBattle` (`cs_mapx.Dn_StartWildMonsterBattle`) | S→C | `1130/4` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/5` | `araid.endWildMonsterBattle` (`cs_mapx.Up_EndWildMonsterBattle`) | C→S | `1130/5` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/5` | `araid.endWildMonsterBattle` (`cs_mapx.Dn_EndWildMonsterBattle`) | S→C | `1130/5` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/6` | `araid.moveObject` (`cs_mapx.Up_MoveObject`) | C→S | `1130/6` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/6` | `araid.moveObject` (`msg.Empty`) | S→C | `1130/6` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/7` | `araid.stroke` (`cs_mapx.Up_Stroke`) | C→S | `1130/7` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/7` | `araid.stroke` (`msg.Empty`) | S→C | `1130/7` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/8` | `araid.enter` (`cs_mapx.Up_Enter`) | C→S | `1130/8` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/8` | `araid.enter` (`msg.Empty`) | S→C | `1130/8` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/9` | `araid.exit` (`cs_mapx.Up_Exit`) | C→S | `1130/9` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/9` | `araid.exit` (`cs_mapx.Dn_Exit`) | S→C | `1130/9` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/10` | `araid.unlockSpecFog` (`cs_mapx.Up_UnlockSpecFog`) | C→S | `1130/10` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/10` | `araid.unlockSpecFog` (`msg.Empty`) | S→C | `1130/10` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/11` | `araid.moveInRange` (`cs_mapx.Up_MoveInRange`) | C→S | `1130/11` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/11` | `araid.moveInRange` (`msg.Empty`) | S→C | `1130/11` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/12` | `araid.moveInBpRange` (`cs_mapx.Up_MoveInBpRange`) | C→S | `1130/12` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/12` | `araid.moveInBpRange` (`cs_mapx.Dn_MoveInBpRange`) | S→C | `1130/12` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/13` | `araid.moveOutBpRange` (`cs_mapx.Up_MoveOutBpRange`) | C→S | `1130/13` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/13` | `araid.moveOutBpRange` (`cs_mapx.Dn_MoveOutBpRange`) | S→C | `1130/13` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/14` | `araid.overwhelmWildMonster` (`cs_mapx.Up_OverwhelmWildMonster`) | C→S | `1130/14` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/14` | `araid.overwhelmWildMonster` (`cs_mapx.Dn_OverwhelmWildMonster`) | S→C | `1130/14` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/15` | `araid.finishRace` (`cs_mapx.Up_FinishRace`) | C→S | `1130/15` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/15` | `araid.finishRace` (`cs_mapx.Dn_FinishRace`) | S→C | `1130/15` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/18` | `araid.bpReset` (`cs_mapx.Up_BpReset`) | C→S | `1130/18` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/18` | `araid.bpReset` (`cs_mapx.Dn_BpReset`) | S→C | `1130/18` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/19` | `araid.addMapBuff` (`cs_mapx.Up_AddMapBuff`) | C→S | `1130/19` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/19` | `araid.addMapBuff` (`msg.Empty`) | S→C | `1130/19` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/20` | `araid.startDynWildMonsterBattle` (`cs_mapx.Up_StartDynWildMonsterBattle`) | C→S | `1130/20` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/20` | `araid.startDynWildMonsterBattle` (`cs_mapx.Dn_StartDynWildMonsterBattle`) | S→C | `1130/20` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/21` | `araid.endDynWildMonsterBattle` (`cs_mapx.Up_EndDynWildMonsterBattle`) | C→S | `1130/21` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/21` | `araid.endDynWildMonsterBattle` (`cs_mapx.Dn_EndDynWildMonsterBattle`) | S→C | `1130/21` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/22` | `araid.recvDynTreasure` (`cs_mapx.Up_RecvDynTreasure`) | C→S | `1130/22` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/22` | `araid.recvDynTreasure` (`cs_mapx.Dn_RecvDynTreasure`) | S→C | `1130/22` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/23` | `araid.dgWildMonsterBattle` (`cs_mapx.Up_DgWildMonsterBattle`) | C→S | `1130/23` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/23` | `araid.dgWildMonsterBattle` (`cs_mapx.Dn_DgWildMonsterBattle`) | S→C | `1130/23` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/24` | `araid.transport` (`cs_mapx.Up_Transport`) | C→S | `1130/24` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/24` | `araid.transport` (`msg.MapLocx`) | S→C | `1130/24` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/25` | `araid.activateTransport` (`cs_mapx.Up_ActivateTransport`) | C→S | `1130/25` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/25` | `araid.activateTransport` (`cs_mapx.Dn_ActivateTransport`) | S→C | `1130/25` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/26` | `araid.overwhelmDgWildMonster` (`cs_mapx.Up_OverwhelmDgWildMonster`) | C→S | `1130/26` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/26` | `araid.overwhelmDgWildMonster` (`cs_mapx.Dn_OverwhelmDgWildMonster`) | S→C | `1130/26` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/27` | `araid.jumpToLoc` (`cs_mapx.Up_JumpToLoc`) | C→S | `1130/27` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/27` | `araid.jumpToLoc` (`msg.Empty`) | S→C | `1130/27` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/28` | `araid.delMapBuff` (`cs_mapx.Up_DelMapBuff`) | C→S | `1130/28` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/28` | `araid.delMapBuff` (`msg.Empty`) | S→C | `1130/28` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/29` | `araid.syncCountdown` (`cs_mapx.Up_SyncCountdown`) | C→S | `1130/29` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/29` | `araid.syncCountdown` (`cs_mapx.Dn_SyncCountdown`) | S→C | `1130/29` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/30` | `araid.bpCountdownEnd` (`cs_mapx.Up_BpCountdownEnd`) | C→S | `1130/30` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1130/30` | `araid.bpCountdownEnd` (`cs_mapx.Dn_BpCountdownEnd`) | S→C | `1130/30` | araid | SCHEMA | `cs/araid/araid.proto` |
| `1131/1` | `camp_pet.levelUp` (`camp_pet.Up_LevelUp`) | C→S | `1131/1` | camp_pet | DECODED | `cs/camp_pet/camp_pet.proto`; decoded: yes |
| `1131/1` | `camp_pet.levelUp` (`msg.Cost`) | S→C | `1131/1` | camp_pet | DECODED | `cs/camp_pet/camp_pet.proto`; decoded: yes |
| `1131/2` | `camp_pet.swap` (`camp_pet.Up_Swap`) | C→S | `1131/2` | camp_pet | SCHEMA | `cs/camp_pet/camp_pet.proto` |
| `1131/2` | `camp_pet.swap` (`msg.Cost`) | S→C | `1131/2` | camp_pet | SCHEMA | `cs/camp_pet/camp_pet.proto` |
| `1131/3` | `camp_pet.resetAll` (`uint32`) | C→S | `1131/3` | camp_pet | SCHEMA | `cs/camp_pet/camp_pet.proto` |
| `1131/3` | `camp_pet.resetAll` (`camp_pet.Dn_ResetAll`) | S→C | `1131/3` | camp_pet | SCHEMA | `cs/camp_pet/camp_pet.proto` |
| `1132/1` | `guild_vault.openPanel` (`msg.Empty`) | C→S | `1132/1` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/1` | `guild_vault.openPanel` (`guild_vault.Dn_OpenPanel`) | S→C | `1132/1` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/2` | `guild_vault.uncover` (`guild_vault.Up_Uncover`) | C→S | `1132/2` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/2` | `guild_vault.uncover` (`guild_vault.Dn_Uncover`) | S→C | `1132/2` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/3` | `guild_vault.dice` (`bool`) | C→S | `1132/4` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/3` | `guild_vault.exitPanel` (`msg.Empty`) | S→C | `1132/7` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/4` | `guild_vault.autoBattle` (`cs_common.Up_AutoBattle`) | C→S | `1132/5` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/4` | `guild_vault.dice` (`guild_vault.Dn_Dice`) | S→C | `1132/3` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/5` | `guild_vault.openTreasure` (`guild_vault.MapEvent`) | C→S | `1132/6` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/5` | `guild_vault.autoBattle` (`guild_vault.Dn_AutoBattle`) | S→C | `1132/4` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/6` | `guild_vault.submitOrder` (`guild_vault.Up_SubmitOrder`) | C→S | `1132/7` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/6` | `guild_vault.openTreasure` (`guild_vault.Dn_OpenTreasure`) | S→C | `1132/5` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/7` | `guild_vault.exitPanel` (`msg.Empty`) | C→S | `1132/3` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/7` | `guild_vault.submitOrder` (`msg.CostReward`) | S→C | `1132/6` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/8` | `guild_vault.recvPriceReward` (`msg.Empty`) | C→S | `1132/8` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/8` | `guild_vault.recvPriceReward` (`msg.Reward`) | S→C | `1132/8` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/9` | `guild_vault.recvNoteReward` (`uint32`) | C→S | `1132/9` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/9` | `guild_vault.recvNoteReward` (`msg.Reward`) | S→C | `1132/9` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/10` | `guild_vault.sellItem` (`guild_vault.Up_SellItem`) | C→S | `1132/10` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/10` | `guild_vault.sellItem` (`msg.Reward`) | S→C | `1132/10` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/11` | `guild_vault.useItem` (`guild_vault.Up_UseItem`) | C→S | `1132/11` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/11` | `guild_vault.useItem` (`guild_vault.Dn_UseItem`) | S→C | `1132/11` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/12` | `guild_vault.openNotePanel` (`msg.Empty`) | C→S | `1132/12` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/12` | `guild_vault.openNotePanel` (`guild_vault.Dn_OpenNotePanel`) | S→C | `1132/12` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/13` | `guild_vault.openShopPanel` (`msg.Empty`) | C→S | `1132/13` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1132/13` | `guild_vault.openShopPanel` (`guild_vault.Dn_OpenShopPanel`) | S→C | `1132/13` | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `1133/1` | `tycoon.openPanel` (`msg.Empty`) | C→S | `1133/1` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/1` | `tycoon.openPanel` (`tycoon.Dn_OpenPanel`) | S→C | `1133/1` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/2` | `tycoon.roll` (`uint32`) | C→S | `1133/2` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/2` | `tycoon.roll` (`tycoon.Dn_Roll`) | S→C | `1133/2` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/3` | `tycoon.upgrade` (`uint32`) | C→S | `1133/3` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/3` | `tycoon.upgrade` (`tycoon.Dn_Upgrade`) | S→C | `1133/3` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/4` | `tycoon.queryRecords` (`msg.Empty`) | C→S | `1133/4` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/4` | `tycoon.queryRecords` (`tycoon.Dn_QueryRecords`) | S→C | `1133/4` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/5` | `tycoon.queryRevengeOppo` (`tycoon.Up_QueryRevengeOppo`) | C→S | `1133/5` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/5` | `tycoon.queryRevengeOppo` (`tycoon.Dn_QueryRevengeOppo`) | S→C | `1133/5` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/6` | `tycoon.autoRevengeBattle` (`cs_common.Up_AutoBattle`) | C→S | `1133/6` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/6` | `tycoon.autoRevengeBattle` (`tycoon.Dn_AutoRevengeBattle`) | S→C | `1133/6` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/7` | `tycoon.recvRentDividend` (`tycoon.Up_RecvRentDividend`) | C→S | `1133/7` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/7` | `tycoon.recvRentDividend` (`uint32`) | S→C | `1133/7` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/8` | `tycoon.buyDice` (`tycoon.Up_BuyDice`) | C→S | `1133/8` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/8` | `tycoon.buyDice` (`msg.CostReward`) | S→C | `1133/8` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/9` | `tycoon.reportIMMsg` (`tycoon.Up_ReportIMMsg`) | C→S | `1133/9` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/9` | `tycoon.reportIMMsg` (`msg.Empty`) | S→C | `1133/9` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/10` | `tycoon.searchBoss` (`uint32`) | C→S | `1133/10` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/10` | `tycoon.searchBoss` (`tycoon.Dn_SearchBoss`) | S→C | `1133/10` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/11` | `tycoon.startBossBattle` (`cs_common.Up_StartBattle`) | C→S | `1133/11` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/11` | `tycoon.startBossBattle` (`cs_common.Dn_StartBattle`) | S→C | `1133/11` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/12` | `tycoon.endBossBattle` (`cs_common.Up_EndBattle`) | C→S | `1133/12` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1133/12` | `tycoon.endBossBattle` (`tycoon.Dn_EndBossBattle`) | S→C | `1133/12` | tycoon | SCHEMA | `cs/tycoon/tycoon.proto` |
| `1134/1` | `hero_vote.openPanel` (`msg.Empty`) | C→S | `1134/1` | hero_vote | SCHEMA | `cs/hero_vote/hero_vote.proto` |
| `1134/1` | `hero_vote.openPanel` (`hero_vote.Dn_OpenPanel`) | S→C | `1134/1` | hero_vote | SCHEMA | `cs/hero_vote/hero_vote.proto` |
| `1134/2` | `hero_vote.vote` (`hero_vote.Up_Vote`) | C→S | `1134/2` | hero_vote | SCHEMA | `cs/hero_vote/hero_vote.proto` |
| `1134/2` | `hero_vote.vote` (`msg.CostReward`) | S→C | `1134/2` | hero_vote | SCHEMA | `cs/hero_vote/hero_vote.proto` |
| `1134/3` | `hero_vote.recvGift` (`hero_vote.Up_RecvGift`) | C→S | `1134/3` | hero_vote | SCHEMA | `cs/hero_vote/hero_vote.proto` |
| `1134/3` | `hero_vote.recvGift` (`msg.Reward`) | S→C | `1134/3` | hero_vote | SCHEMA | `cs/hero_vote/hero_vote.proto` |
| `1134/4` | `hero_vote.queryAcquaintance` (`msg.Empty`) | C→S | `1134/4` | hero_vote | SCHEMA | `cs/hero_vote/hero_vote.proto` |
| `1134/4` | `hero_vote.queryAcquaintance` (`hero_vote.Dn_QueryAcquaintance`) | S→C | `1134/4` | hero_vote | SCHEMA | `cs/hero_vote/hero_vote.proto` |
| `1135/1` | `land.move` (`cs_mapx.Up_Move`) | C→S | `1135/1` | land | DECODED | `cs/land/land.proto`; decoded: yes |
| `1135/1` | `land.move` (`cs_mapx.Dn_Move`) | S→C | `1135/1` | land | DECODED | `cs/land/land.proto`; decoded: yes |
| `1135/2` | `land.recvTreasure` (`cs_mapx.Up_RecvTreasure`) | C→S | `1135/2` | land | DECODED | `cs/land/land.proto`; decoded: yes |
| `1135/2` | `land.recvTreasure` (`cs_mapx.Dn_RecvTreasure`) | S→C | `1135/2` | land | DECODED | `cs/land/land.proto`; decoded: yes |
| `1135/3` | `land.bpClickObj` (`cs_mapx.Up_BpClickObj`) | C→S | `1135/3` | land | DECODED | `cs/land/land.proto`; decoded: yes |
| `1135/3` | `land.bpClickObj` (`cs_mapx.Dn_BpClickObj`) | S→C | `1135/3` | land | DECODED | `cs/land/land.proto`; decoded: yes |
| `1135/4` | `land.startWildMonsterBattle` (`cs_mapx.Up_StartWildMonsterBattle`) | C→S | `1135/4` | land | SCHEMA | `cs/land/land.proto` |
| `1135/4` | `land.startWildMonsterBattle` (`cs_mapx.Dn_StartWildMonsterBattle`) | S→C | `1135/4` | land | SCHEMA | `cs/land/land.proto` |
| `1135/5` | `land.endWildMonsterBattle` (`cs_mapx.Up_EndWildMonsterBattle`) | C→S | `1135/5` | land | SCHEMA | `cs/land/land.proto` |
| `1135/5` | `land.endWildMonsterBattle` (`cs_mapx.Dn_EndWildMonsterBattle`) | S→C | `1135/5` | land | SCHEMA | `cs/land/land.proto` |
| `1135/6` | `land.moveObject` (`cs_mapx.Up_MoveObject`) | C→S | `1135/6` | land | SCHEMA | `cs/land/land.proto` |
| `1135/6` | `land.moveObject` (`msg.Empty`) | S→C | `1135/6` | land | SCHEMA | `cs/land/land.proto` |
| `1135/7` | `land.stroke` (`cs_mapx.Up_Stroke`) | C→S | `1135/7` | land | SCHEMA | `cs/land/land.proto` |
| `1135/7` | `land.stroke` (`msg.Empty`) | S→C | `1135/7` | land | SCHEMA | `cs/land/land.proto` |
| `1135/8` | `land.enter` (`cs_mapx.Up_Enter`) | C→S | `1135/8` | land | SCHEMA | `cs/land/land.proto` |
| `1135/8` | `land.enter` (`msg.Empty`) | S→C | `1135/8` | land | SCHEMA | `cs/land/land.proto` |
| `1135/9` | `land.unlockSpecFog` (`cs_mapx.Up_UnlockSpecFog`) | C→S | `1135/9` | land | DECODED | `cs/land/land.proto`; decoded: yes |
| `1135/9` | `land.unlockSpecFog` (`msg.Empty`) | S→C | `1135/9` | land | DECODED | `cs/land/land.proto`; decoded: yes |
| `1135/10` | `land.moveInRange` (`cs_mapx.Up_MoveInRange`) | C→S | `1135/10` | land | SCHEMA | `cs/land/land.proto` |
| `1135/10` | `land.moveInRange` (`msg.Empty`) | S→C | `1135/10` | land | SCHEMA | `cs/land/land.proto` |
| `1135/11` | `land.moveInBpRange` (`cs_mapx.Up_MoveInBpRange`) | C→S | `1135/11` | land | SCHEMA | `cs/land/land.proto` |
| `1135/11` | `land.moveInBpRange` (`cs_mapx.Dn_MoveInBpRange`) | S→C | `1135/11` | land | SCHEMA | `cs/land/land.proto` |
| `1135/12` | `land.moveOutBpRange` (`cs_mapx.Up_MoveOutBpRange`) | C→S | `1135/12` | land | SCHEMA | `cs/land/land.proto` |
| `1135/12` | `land.moveOutBpRange` (`cs_mapx.Dn_MoveOutBpRange`) | S→C | `1135/12` | land | SCHEMA | `cs/land/land.proto` |
| `1135/13` | `land.bpReset` (`cs_mapx.Up_BpReset`) | C→S | `1135/13` | land | SCHEMA | `cs/land/land.proto` |
| `1135/13` | `land.bpReset` (`cs_mapx.Dn_BpReset`) | S→C | `1135/13` | land | SCHEMA | `cs/land/land.proto` |
| `1135/14` | `land.addMapBuff` (`cs_mapx.Up_AddMapBuff`) | C→S | `1135/14` | land | SCHEMA | `cs/land/land.proto` |
| `1135/14` | `land.addMapBuff` (`msg.Empty`) | S→C | `1135/14` | land | SCHEMA | `cs/land/land.proto` |
| `1135/15` | `land.startDynWildMonsterBattle` (`cs_mapx.Up_StartDynWildMonsterBattle`) | C→S | `1135/15` | land | SCHEMA | `cs/land/land.proto` |
| `1135/15` | `land.startDynWildMonsterBattle` (`cs_mapx.Dn_StartDynWildMonsterBattle`) | S→C | `1135/15` | land | SCHEMA | `cs/land/land.proto` |
| `1135/16` | `land.endDynWildMonsterBattle` (`cs_mapx.Up_EndDynWildMonsterBattle`) | C→S | `1135/16` | land | SCHEMA | `cs/land/land.proto` |
| `1135/16` | `land.endDynWildMonsterBattle` (`cs_mapx.Dn_EndDynWildMonsterBattle`) | S→C | `1135/16` | land | SCHEMA | `cs/land/land.proto` |
| `1135/17` | `land.recvDynTreasure` (`cs_mapx.Up_RecvDynTreasure`) | C→S | `1135/17` | land | SCHEMA | `cs/land/land.proto` |
| `1135/17` | `land.recvDynTreasure` (`cs_mapx.Dn_RecvDynTreasure`) | S→C | `1135/17` | land | SCHEMA | `cs/land/land.proto` |
| `1135/18` | `land.jumpToLoc` (`cs_mapx.Up_JumpToLoc`) | C→S | `1135/18` | land | SCHEMA | `cs/land/land.proto` |
| `1135/18` | `land.jumpToLoc` (`msg.Empty`) | S→C | `1135/18` | land | SCHEMA | `cs/land/land.proto` |
| `1135/101` | `land.moveCarrier` (`uint32`) | C→S | `1135/101` | land | SCHEMA | `cs/land/land.proto` |
| `1135/101` | `land.moveCarrier` (`msg.Empty`) | S→C | `1135/101` | land | SCHEMA | `cs/land/land.proto` |
| `1135/103` | `land.transport` (`cs_mapx.Up_Transport`) | C→S | `1135/103` | land | DECODED | `cs/land/land.proto`; decoded: yes |
| `1135/103` | `land.transport` (`msg.MapLocx`) | S→C | `1135/103` | land | DECODED | `cs/land/land.proto`; decoded: yes |
| `1135/104` | `land.activateTransport` (`cs_mapx.Up_ActivateTransport`) | C→S | `1135/104` | land | DECODED | `cs/land/land.proto`; decoded: yes |
| `1135/104` | `land.activateTransport` (`cs_mapx.Dn_ActivateTransport`) | S→C | `1135/104` | land | DECODED | `cs/land/land.proto`; decoded: yes |
| `1135/105` | `land.zoneMonsterStartBattle` (`land.Up_ZoneMonsterStartBattle`) | C→S | `1135/105` | land | SCHEMA | `cs/land/land.proto` |
| `1135/105` | `land.zoneMonsterStartBattle` (`cs_common.Dn_StartBattle`) | S→C | `1135/105` | land | SCHEMA | `cs/land/land.proto` |
| `1135/106` | `land.zoneMonsterEndBattle` (`cs_common.Up_EndBattle`) | C→S | `1135/106` | land | SCHEMA | `cs/land/land.proto` |
| `1135/106` | `land.zoneMonsterEndBattle` (`land.Dn_ZoneMonsterEndBattle`) | S→C | `1135/106` | land | SCHEMA | `cs/land/land.proto` |
| `1135/109` | `land.jump` (`uint32`) | C→S | `1135/109` | land | DECODED | `cs/land/land.proto`; decoded: yes |
| `1135/109` | `land.jump` (`msg.Empty`) | S→C | `1135/109` | land | DECODED | `cs/land/land.proto`; decoded: yes |
| `1135/110` | `land.overwhelmWildMonster` (`cs_mapx.Up_OverwhelmWildMonster`) | C→S | `1135/110` | land | SCHEMA | `cs/land/land.proto` |
| `1135/110` | `land.overwhelmWildMonster` (`cs_mapx.Dn_OverwhelmWildMonster`) | S→C | `1135/110` | land | SCHEMA | `cs/land/land.proto` |
| `1135/111` | `land.finishRace` (`cs_mapx.Up_FinishRace`) | C→S | `1135/111` | land | SCHEMA | `cs/land/land.proto` |
| `1135/111` | `land.finishRace` (`cs_mapx.Dn_FinishRace`) | S→C | `1135/111` | land | SCHEMA | `cs/land/land.proto` |
| `1135/112` | `land.dramaMonsterStartBattle` (`cs_mapx.Up_StartDramaMonsterBattle`) | C→S | `1135/112` | land | SCHEMA | `cs/land/land.proto` |
| `1135/112` | `land.dramaMonsterStartBattle` (`cs_mapx.Dn_StartDramaMonsterBattle`) | S→C | `1135/112` | land | SCHEMA | `cs/land/land.proto` |
| `1135/113` | `land.dramaMonsterEndBattle` (`cs_mapx.Up_EndDramaMonsterBattle`) | C→S | `1135/113` | land | SCHEMA | `cs/land/land.proto` |
| `1135/113` | `land.dramaMonsterEndBattle` (`cs_mapx.Dn_EndDramaMonsterBattle`) | S→C | `1135/113` | land | SCHEMA | `cs/land/land.proto` |
| `1135/114` | `land.changeZoneGroup` (`uint32`) | C→S | `1135/114` | land | SCHEMA | `cs/land/land.proto` |
| `1135/114` | `land.changeZoneGroup` (`msg.Empty`) | S→C | `1135/114` | land | SCHEMA | `cs/land/land.proto` |
| `1135/115` | `land.track` (`msg.MapTrack`) | C→S | `1135/115` | land | SCHEMA | `cs/land/land.proto` |
| `1135/115` | `land.track` (`msg.Empty`) | S→C | `1135/115` | land | SCHEMA | `cs/land/land.proto` |
| `1135/116` | `land.startNpcBattle` (`cs_mapx.Up_StartNpcBattle`) | C→S | `1135/116` | land | SCHEMA | `cs/land/land.proto` |
| `1135/116` | `land.startNpcBattle` (`cs_mapx.Dn_StartNpcBattle`) | S→C | `1135/116` | land | SCHEMA | `cs/land/land.proto` |
| `1135/117` | `land.endNpcBattle` (`cs_mapx.Up_EndNpcBattle`) | C→S | `1135/117` | land | SCHEMA | `cs/land/land.proto` |
| `1135/117` | `land.endNpcBattle` (`cs_mapx.Dn_EndNpcBattle`) | S→C | `1135/117` | land | SCHEMA | `cs/land/land.proto` |
| `1135/118` | `land.delMapBuff` (`cs_mapx.Up_DelMapBuff`) | C→S | `1135/118` | land | SCHEMA | `cs/land/land.proto` |
| `1135/118` | `land.delMapBuff` (`msg.Empty`) | S→C | `1135/118` | land | SCHEMA | `cs/land/land.proto` |
| `1135/119` | `land.backMap` (`cs_mapx.Up_BackMap`) | C→S | `1135/119` | land | SCHEMA | `cs/land/land.proto` |
| `1135/119` | `land.backMap` (`msg.MapLocx`) | S→C | `1135/119` | land | SCHEMA | `cs/land/land.proto` |
| `1135/120` | `land.detectObject` (`cs_mapx.Up_DetectObject`) | C→S | `1135/120` | land | SCHEMA | `cs/land/land.proto` |
| `1135/120` | `land.detectObject` (`cs_mapx.Dn_DetectObject`) | S→C | `1135/120` | land | SCHEMA | `cs/land/land.proto` |
| `1135/121` | `land.setMonsterAvatar` (`cs_mapx.Up_SetMonsterAvatar`) | C→S | `1135/121` | land | SCHEMA | `cs/land/land.proto` |
| `1135/121` | `land.setMonsterAvatar` (`msg.Empty`) | S→C | `1135/121` | land | SCHEMA | `cs/land/land.proto` |
| `1136/1` | `therapy.healNpc` (`therapy.Up_HealNpc`) | C→S | `1136/2` | therapy | SCHEMA | `cs/therapy/therapy.proto` |
| `1136/2` | `therapy.makeMedicine` (`therapy.Up_MakeMedicine`) | C→S | `1136/3` | therapy | SCHEMA | `cs/therapy/therapy.proto` |
| `1136/2` | `therapy.healNpc` (`therapy.Dn_HealNpc`) | S→C | `1136/1` | therapy | SCHEMA | `cs/therapy/therapy.proto` |
| `1136/3` | `therapy.makeMedicine` (`therapy.Dn_MakeMedicine`) | S→C | `1136/2` | therapy | SCHEMA | `cs/therapy/therapy.proto` |
| `1137/1` | `tower.openPanel` (`msg.Empty`) | C→S | `1137/1` | tower | DECODED | `cs/tower/tower.proto`; decoded: yes |
| `1137/1` | `tower.openPanel` (`tower.Dn_OpenPanel`) | S→C | `1137/1` | tower | DECODED | `cs/tower/tower.proto`; decoded: yes |
| `1137/2` | `tower.startBattle` (`cs_common.Up_StartBattle`) | C→S | `1137/2` | tower | DECODED | `cs/tower/tower.proto`; decoded: yes |
| `1137/2` | `tower.startBattle` (`cs_common.Dn_StartBattle`) | S→C | `1137/2` | tower | DECODED | `cs/tower/tower.proto`; decoded: yes |
| `1137/3` | `tower.endBattle` (`cs_common.Up_EndBattle`) | C→S | `1137/3` | tower | DECODED | `cs/tower/tower.proto`; decoded: yes |
| `1137/3` | `tower.endBattle` (`tower.Dn_EndBattle`) | S→C | `1137/3` | tower | DECODED | `cs/tower/tower.proto`; decoded: yes |
| `1137/4` | `tower.queryTower` (`tower.Up_QueryTower`) | C→S | `1137/4` | tower | DECODED | `cs/tower/tower.proto`; decoded: yes |
| `1137/4` | `tower.queryTower` (`tower.Dn_QueryTower`) | S→C | `1137/4` | tower | DECODED | `cs/tower/tower.proto`; decoded: yes |
| `1137/5` | `tower.overwhelm` (`enumx.UnitRace`) | C→S | `1137/5` | tower | SCHEMA | `cs/tower/tower.proto` |
| `1137/5` | `tower.overwhelm` (`tower.Dn_Overwhelm`) | S→C | `1137/5` | tower | SCHEMA | `cs/tower/tower.proto` |
| `1138/1` | `gm.addAsset` (`gm.Up_AddAsset`) | C→S | `1138/1` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1` | `gm.addAsset` (`gm.Dn_AddAsset`) | S→C | `1138/1` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/2` | `gm.knightOpen` (`msg.Empty`) | C→S | `1138/2` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/2` | `gm.knightOpen` (`cs_common.Dn_User`) | S→C | `1138/2` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/3` | `gm.changeLand` (`uint32`) | C→S | `1138/3` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/3` | `gm.changeLand` (`cs_common.Dn_LandMap`) | S→C | `1138/3` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/4` | `gm.setLocalArenaScore` (`int64`) | C→S | `1138/4` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/4` | `gm.setLocalArenaScore` (`msg.Empty`) | S→C | `1138/4` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/5` | `gm.setZoneStates` (`gm.Up_SetZoneStates`) | C→S | `1138/5` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/5` | `gm.setZoneStates` (`msg.Empty`) | S→C | `1138/5` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/6` | `gm.setSquadLoc` (`msg.Loc`) | C→S | `1138/6` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/6` | `gm.setSquadLoc` (`msg.Empty`) | S→C | `1138/6` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/7` | `gm.setLocalArenaFrontDays` (`uint32`) | C→S | `1138/7` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/7` | `gm.setLocalArenaFrontDays` (`msg.Empty`) | S→C | `1138/7` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/8` | `gm.unlockModules` (`gm.Up_UnlockModules`) | C→S | `1138/8` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/8` | `gm.unlockModules` (`gm.Dn_UnlockModules`) | S→C | `1138/8` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/9` | `gm.setAllHeroLv` (`uint32`) | C→S | `1138/9` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/9` | `gm.setAllHeroLv` (`msg.Empty`) | S→C | `1138/9` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/10` | `gm.setBestMazeDifficulty` (`uint32`) | C→S | `1138/10` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/10` | `gm.setBestMazeDifficulty` (`msg.Empty`) | S→C | `1138/10` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/11` | `gm.unlockAllGallery` (`msg.Empty`) | C→S | `1138/11` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/11` | `gm.unlockAllGallery` (`msg.Empty`) | S→C | `1138/11` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/12` | `gm.sendMails` (`gm.Up_SendMails`) | C→S | `1138/12` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/12` | `gm.sendMails` (`msg.Empty`) | S→C | `1138/12` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/13` | `gm.sendGlobalMails` (`uint32`) | C→S | `1138/13` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/13` | `gm.sendGlobalMails` (`msg.Empty`) | S→C | `1138/13` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/14` | `gm.addLocalArenaTickets` (`uint32`) | C→S | `1138/14` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/14` | `gm.addLocalArenaTickets` (`msg.Empty`) | S→C | `1138/14` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/15` | `gm.unlockZoneGroup` (`uint32`) | C→S | `1138/15` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/15` | `gm.unlockZoneGroup` (`msg.Empty`) | S→C | `1138/15` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/16` | `gm.setDreamBoss` (`gm.Up_SetDreamBoss`) | C→S | `1138/16` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/16` | `gm.setDreamBoss` (`msg.Empty`) | S→C | `1138/16` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/17` | `gm.finishQuests` (`gm.Up_FinishQuests`) | C→S | `1138/17` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/17` | `gm.finishQuests` (`msg.Empty`) | S→C | `1138/17` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/18` | `gm.setMazeNextRoomID` (`uint32`) | C→S | `1138/18` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/18` | `gm.setMazeNextRoomID` (`msg.Empty`) | S→C | `1138/18` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/19` | `gm.deleteUser` (`int64`) | C→S | `1138/19` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/19` | `gm.deleteUser` (`msg.Empty`) | S→C | `1138/19` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/20` | `gm.execAction` (`string`) | C→S | `1138/20` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/20` | `gm.execAction` (`msg.Empty`) | S→C | `1138/20` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/21` | `gm.addFriendGiftProgress` (`uint32`) | C→S | `1138/21` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/21` | `gm.addFriendGiftProgress` (`uint32`) | S→C | `1138/21` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/22` | `gm.finishExplZone` (`gm.Up_FinishExplZone`) | C→S | `1138/22` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/22` | `gm.finishExplZone` (`msg.Reward`) | S→C | `1138/22` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/23` | `gm.newMysticalCode` (`msg.Empty`) | C→S | `1138/23` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/23` | `gm.newMysticalCode` (`msg.Empty`) | S→C | `1138/23` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/24` | `gm.addIdleTime` (`int64`) | C→S | `1138/24` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/24` | `gm.addIdleTime` (`int64`) | S→C | `1138/24` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/25` | `gm.setArenaPromotionState` (`bool`) | C→S | `1138/25` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/25` | `gm.setArenaPromotionState` (`msg.Empty`) | S→C | `1138/25` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/26` | `gm.arenaPromotionStart` (`msg.Empty`) | C→S | `1138/26` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/26` | `gm.arenaPromotionStart` (`msg.Empty`) | S→C | `1138/26` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/27` | `gm.arenaPromotionEnd` (`msg.Empty`) | C→S | `1138/27` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/27` | `gm.arenaPromotionEnd` (`msg.Empty`) | S→C | `1138/27` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/30` | `gm.addQuickIdleFreeTimes` (`msg.Empty`) | C→S | `1138/30` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/30` | `gm.addQuickIdleFreeTimes` (`msg.Empty`) | S→C | `1138/30` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/31` | `gm.resetQuickIdlePayCD` (`msg.Empty`) | C→S | `1138/31` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/31` | `gm.resetQuickIdlePayCD` (`msg.Empty`) | S→C | `1138/31` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/32` | `gm.simulateCharge` (`gm.Up_SimulateCharge`) | C→S | `1138/32` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/32` | `gm.simulateCharge` (`msg.Empty`) | S→C | `1138/32` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/33` | `gm.counterAdd` (`gm.Up_CounterAdd`) | C→S | `1138/33` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/33` | `gm.counterAdd` (`msg.Empty`) | S→C | `1138/33` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/34` | `gm.bestSet` (`gm.Up_BestSet`) | C→S | `1138/34` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/34` | `gm.bestSet` (`msg.Empty`) | S→C | `1138/34` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/35` | `gm.acceptStep` (`msg.ExplStep`) | C→S | `1138/35` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/35` | `gm.acceptStep` (`gm.Dn_AcceptStep`) | S→C | `1138/35` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/36` | `gm.finishStep` (`msg.ExplStep`) | C→S | `1138/36` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/36` | `gm.finishStep` (`gm.Dn_FinishStep`) | S→C | `1138/36` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/37` | `gm.jumpToStep` (`msg.ExplStep`) | C→S | `1138/37` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/37` | `gm.jumpToStep` (`cs_common.Dn_LandMap`) | S→C | `1138/37` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/38` | `gm.setMazeChallengeID` (`uint32`) | C→S | `1138/38` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/38` | `gm.setMazeChallengeID` (`msg.Empty`) | S→C | `1138/38` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/47` | `gm.simulateRefund` (`gm.Up_SimulateCharge`) | C→S | `1138/47` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/47` | `gm.simulateRefund` (`msg.Empty`) | S→C | `1138/47` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/52` | `gm.wearEquips` (`gm.Up_WearEquips`) | C→S | `1138/52` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/52` | `gm.wearEquips` (`msg.Empty`) | S→C | `1138/52` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/53` | `gm.setHeroesQuality` (`gm.Up_SetHeroesQuality`) | C→S | `1138/53` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/53` | `gm.setHeroesQuality` (`msg.Empty`) | S→C | `1138/53` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/54` | `gm.setExclusive` (`gm.Up_SetExclusive`) | C→S | `1138/54` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/54` | `gm.setExclusive` (`msg.Empty`) | S→C | `1138/54` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/55` | `gm.setAllFairy` (`uint32`) | C→S | `1138/55` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/55` | `gm.setAllFairy` (`msg.Empty`) | S→C | `1138/55` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/57` | `gm.killMonsterOneKey` (`gm.Up_KillMonsterOneKey`) | C→S | `1138/57` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/57` | `gm.killMonsterOneKey` (`msg.Reward`) | S→C | `1138/57` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/58` | `gm.cleanZoneOneKey` (`gm.Up_CleanZoneOneKey`) | C→S | `1138/58` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/58` | `gm.cleanZoneOneKey` (`gm.Dn_CleanZoneOneKey`) | S→C | `1138/58` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/60` | `gm.graidSkipLimit` (`gm.Empty`) | C→S | `1138/60` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/60` | `gm.graidSkipLimit` (`gm.Empty`) | S→C | `1138/60` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/61` | `gm.finishGrowthQuest` (`gm.Up_FinishGrowthQuest`) | C→S | `1138/61` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/61` | `gm.finishGrowthQuest` (`gm.Dn_FinishGrowthQuest`) | S→C | `1138/61` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/62` | `gm.guildCleanTs` (`gm.Empty`) | C→S | `1138/62` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/62` | `gm.guildCleanTs` (`gm.Empty`) | S→C | `1138/62` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/63` | `gm.setSvrOpenTs` (`gm.Int64Sign`) | C→S | `1138/63` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/63` | `gm.setSvrOpenTs` (`gm.Empty`) | S→C | `1138/63` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/64` | `gm.unlockTrigger` (`gm.Up_UnlockTrigger`) | C→S | `1138/64` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/64` | `gm.unlockTrigger` (`gm.Empty`) | S→C | `1138/64` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/65` | `gm.setTowerFloorID` (`msg.Tower`) | C→S | `1138/65` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/65` | `gm.setTowerFloorID` (`msg.Reward`) | S→C | `1138/65` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/66` | `gm.clearAllBattleRetryCD` (`gm.Empty`) | C→S | `1138/66` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/66` | `gm.clearAllBattleRetryCD` (`gm.Empty`) | S→C | `1138/66` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/67` | `gm.finishActQuests` (`gm.Up_FinishActQuests`) | C→S | `1138/67` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/67` | `gm.finishActQuests` (`gm.Empty`) | S→C | `1138/67` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/68` | `gm.setMonthlyCardLeftCount` (`gm.Up_SetMonthlyCardLeftCount`) | C→S | `1138/68` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/68` | `gm.setMonthlyCardLeftCount` (`msg.MonthlyCard`) | S→C | `1138/68` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/69` | `gm.changeClusterTime` (`gm.Int64Sign`) | C→S | `1138/69` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/69` | `gm.changeClusterTime` (`gm.Empty`) | S→C | `1138/69` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/70` | `gm.addDreamBossTimes` (`gm.Uint32`) | C→S | `1138/70` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/70` | `gm.addDreamBossTimes` (`gm.Empty`) | S→C | `1138/70` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/71` | `gm.simulateChargeVoucher` (`gm.Up_SimulateCharge`) | C→S | `1138/71` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/71` | `gm.simulateChargeVoucher` (`gm.Empty`) | S→C | `1138/71` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/72` | `gm.dryRunOverwhelmWildMonster` (`uint32`) | C→S | `1138/72` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/72` | `gm.dryRunOverwhelmWildMonster` (`gm.Dn_DryRunOverwhelmWildMonster`) | S→C | `1138/72` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/73` | `gm.setBoostSucc` (`gm.Up_SetBoostSucc`) | C→S | `1138/73` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/73` | `gm.setBoostSucc` (`msg.Empty`) | S→C | `1138/73` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/74` | `gm.setKnightLv` (`gm.Up_SetKnightLv`) | C→S | `1138/74` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/74` | `gm.setKnightLv` (`msg.Empty`) | S→C | `1138/74` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/75` | `gm.setBtRecordRecommend` (`gm.Up_SetBtRecordRecommend`) | C→S | `1138/75` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/75` | `gm.setBtRecordRecommend` (`msg.Empty`) | S→C | `1138/75` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/76` | `gm.finishStage` (`gm.Up_FinishStage`) | C→S | `1138/76` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/76` | `gm.finishStage` (`cs_common.Dn_User`) | S→C | `1138/76` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/77` | `gm.setMazeFieldSkillID` (`uint32`) | C→S | `1138/77` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/77` | `gm.setMazeFieldSkillID` (`msg.Empty`) | S→C | `1138/77` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/78` | `gm.teamBattleEnterRoom` (`gm.Up_TeamBattleEnterRoom`) | C→S | `1138/78` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/78` | `gm.teamBattleEnterRoom` (`msg.Empty`) | S→C | `1138/78` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/79` | `gm.graidClearMember` (`msg.Empty`) | C→S | `1138/79` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/79` | `gm.graidClearMember` (`graid.Dn_GRaid`) | S→C | `1138/79` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/80` | `gm.graidChangeRound` (`gm.Uint32`) | C→S | `1138/80` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/80` | `gm.graidChangeRound` (`graid.Dn_GRaid`) | S→C | `1138/80` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/84` | `gm.graidFinishPath` (`gm.Up_GRaidFinishPath`) | C→S | `1138/84` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/84` | `gm.graidFinishPath` (`graid.Dn_GRaidBattleChange`) | S→C | `1138/84` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/85` | `gm.graidFinishPathMonster` (`gm.Up_GRaidFinishPathMonster`) | C→S | `1138/85` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/85` | `gm.graidFinishPathMonster` (`graid.Dn_GRaidBattleChange`) | S→C | `1138/85` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/86` | `gm.graidFinishArea` (`gm.Up_GRaidFinishArea`) | C→S | `1138/86` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/86` | `gm.graidFinishArea` (`graid.Dn_GRaidBattleChange`) | S→C | `1138/86` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/87` | `gm.graidFinishLast` (`msg.Empty`) | C→S | `1138/87` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/87` | `gm.graidFinishLast` (`graid.Dn_GRaidBattleChange`) | S→C | `1138/87` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/88` | `gm.graidAddPoint` (`uint32`) | C→S | `1138/88` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/88` | `gm.graidAddPoint` (`gm.Dn_GRaidPoint`) | S→C | `1138/88` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/89` | `gm.graidResetPointReward` (`msg.Empty`) | C→S | `1138/89` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/89` | `gm.graidResetPointReward` (`gm.Dn_GRaidPoint`) | S→C | `1138/89` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/90` | `gm.graidAddGachaKey` (`uint32`) | C→S | `1138/90` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/90` | `gm.graidAddGachaKey` (`gm.Dn_GRaidPoint`) | S→C | `1138/90` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/92` | `gm.recvHuntRewards` (`gm.Up_HuntRecvRewards`) | C→S | `1138/92` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/92` | `gm.recvHuntRewards` (`msg.Reward`) | S→C | `1138/92` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/93` | `gm.graidSetAreaHP` (`gm.Up_GRaidSetAreaHP`) | C→S | `1138/93` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/93` | `gm.graidSetAreaHP` (`graid.Dn_GRaid`) | S→C | `1138/93` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/94` | `gm.huntFakeSuccess` (`msg.Empty`) | C→S | `1138/94` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/94` | `gm.huntFakeSuccess` (`msg.Empty`) | S→C | `1138/94` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/95` | `gm.addImpulseGift` (`uint32`) | C→S | `1138/95` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/95` | `gm.addImpulseGift` (`msg.Empty`) | S→C | `1138/95` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/96` | `gm.cloneUser` (`gm.Up_CloneUser`) | C→S | `1138/96` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/96` | `gm.cloneUser` (`gm.Dn_CloneUser`) | S→C | `1138/96` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/97` | `gm.clientCmd` (`string`) | C→S | `1138/97` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/97` | `gm.clientCmd` (`string`) | S→C | `1138/97` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/98` | `gm.duelNextPhase` (`msg.Empty`) | C→S | `1138/98` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/98` | `gm.duelNextPhase` (`msg.Empty`) | S→C | `1138/98` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/99` | `gm.setDuelScore` (`int64`) | C→S | `1138/99` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/99` | `gm.setDuelScore` (`msg.Empty`) | S→C | `1138/99` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/100` | `gm.setDuelTourRound` (`gm.Up_SetDuelTourRound`) | C→S | `1138/100` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/100` | `gm.setDuelTourRound` (`msg.Empty`) | S→C | `1138/100` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/102` | `gm.addGuildBox` (`gm.Up_AddGuildBox`) | C→S | `1138/102` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/102` | `gm.addGuildBox` (`msg.Empty`) | S→C | `1138/102` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/104` | `gm.createGuild` (`guild.Up_Create`) | C→S | `1138/104` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/104` | `gm.createGuild` (`guild.Dn_Create`) | S→C | `1138/104` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/105` | `gm.forceSettleGuildBox` (`msg.Empty`) | C→S | `1138/105` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/105` | `gm.forceSettleGuildBox` (`msg.Empty`) | S→C | `1138/105` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/106` | `gm.addHeroSkin` (`gm.Up_AddHeroSkin`) | C→S | `1138/106` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/106` | `gm.addHeroSkin` (`msg.Reward`) | S→C | `1138/106` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/107` | `gm.addTitle` (`msg.UnlockedTitle`) | C→S | `1138/107` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/107` | `gm.addTitle` (`msg.Empty`) | S→C | `1138/107` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/108` | `gm.finishToStep` (`msg.ExplStep`) | C→S | `1138/108` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/108` | `gm.finishToStep` (`msg.Empty`) | S→C | `1138/108` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/109` | `gm.attackMegaBoss` (`gm.Up_AttackMegaBoss`) | C→S | `1138/109` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/109` | `gm.attackMegaBoss` (`msg.Empty`) | S→C | `1138/109` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/110` | `gm.resetMegaBoss` (`uint32`) | C→S | `1138/110` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/110` | `gm.resetMegaBoss` (`msg.Empty`) | S→C | `1138/110` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/111` | `gm.setMegaBossAutoWeak` (`gm.Up_SetMegaBossAutoWeak`) | C→S | `1138/111` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/111` | `gm.setMegaBossAutoWeak` (`msg.Empty`) | S→C | `1138/111` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/112` | `gm.clearMegaBossCD` (`msg.Empty`) | C→S | `1138/112` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/112` | `gm.clearMegaBossCD` (`msg.Empty`) | S→C | `1138/112` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/113` | `gm.clearMegaBossUserData` (`msg.Empty`) | C→S | `1138/113` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/113` | `gm.clearMegaBossUserData` (`msg.Empty`) | S→C | `1138/113` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/114` | `gm.detectBlock` (`msg.LocX`) | C→S | `1138/114` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/114` | `gm.detectBlock` (`gm.Dn_DetectBlock`) | S→C | `1138/114` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/115` | `gm.duelBornBuild` (`gm.Up_DuelBornBuild`) | C→S | `1138/115` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/115` | `gm.duelBornBuild` (`msg.Empty`) | S→C | `1138/115` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/116` | `gm.addImpulseGiftGroup` (`uint32`) | C→S | `1138/116` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/116` | `gm.addImpulseGiftGroup` (`msg.Empty`) | S→C | `1138/116` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/117` | `gm.overwhelmWildMonster` (`uint32`) | C→S | `1138/117` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/117` | `gm.overwhelmWildMonster` (`gm.Dn_OverwhelmWildMonster`) | S→C | `1138/117` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/118` | `gm.unlockTownPhase` (`uint32`) | C→S | `1138/118` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/118` | `gm.unlockTownPhase` (`msg.Empty`) | S→C | `1138/118` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/119` | `gm.setDailyLoginDay` (`uint32`) | C→S | `1138/119` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/119` | `gm.setDailyLoginDay` (`msg.Empty`) | S→C | `1138/119` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/120` | `gm.addHeroDailyTrust` (`gm.Up_AddHeroDailyTrust`) | C→S | `1138/120` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/120` | `gm.addHeroDailyTrust` (`msg.Empty`) | S→C | `1138/120` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/121` | `gm.setAbyssFloorID` (`uint32`) | C→S | `1138/121` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/121` | `gm.setAbyssFloorID` (`msg.Reward`) | S→C | `1138/121` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/122` | `gm.addGalleryArchives` (`gm.Up_AddGalleryArchives`) | C→S | `1138/122` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/122` | `gm.addGalleryArchives` (`msg.Empty`) | S→C | `1138/122` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/123` | `gm.unlockQuestManagerGroup` (`uint32`) | C→S | `1138/123` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/123` | `gm.unlockQuestManagerGroup` (`msg.Empty`) | S→C | `1138/123` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/124` | `gm.transferUser` (`gm.Up_TransferUser`) | C→S | `1138/124` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/124` | `gm.transferUser` (`msg.Empty`) | S→C | `1138/124` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/125` | `gm.addGuildSculpture` (`gm.Uint32`) | C→S | `1138/125` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/125` | `gm.addGuildSculpture` (`msg.Empty`) | S→C | `1138/125` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/126` | `gm.initEp` (`enumx.SeasonType`) | C→S | `1138/126` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/126` | `gm.initEp` (`msg.Empty`) | S→C | `1138/126` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/127` | `gm.wzArenaSetRank` (`gm.Uint32`) | C→S | `1138/127` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/127` | `gm.wzArenaSetRank` (`msg.Empty`) | S→C | `1138/127` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/128` | `gm.wzArenaAddTicket` (`gm.Uint32`) | C→S | `1138/128` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/128` | `gm.wzArenaAddTicket` (`msg.Empty`) | S→C | `1138/128` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/129` | `gm.wzArenaSendDailyReward` (`msg.Empty`) | C→S | `1138/129` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/129` | `gm.wzArenaSendDailyReward` (`msg.Empty`) | S→C | `1138/129` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/130` | `gm.wzArenaResetBestRank` (`msg.Empty`) | C→S | `1138/130` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/130` | `gm.wzArenaResetBestRank` (`msg.Empty`) | S→C | `1138/130` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/131` | `gm.wzArenaRefreshOppo` (`enumx.WzArenaOppoType`) | C→S | `1138/131` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/131` | `gm.wzArenaRefreshOppo` (`msg.Empty`) | S→C | `1138/131` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/132` | `gm.setAllHeroEpLv` (`uint32`) | C→S | `1138/132` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/132` | `gm.setAllHeroEpLv` (`msg.Empty`) | S→C | `1138/132` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/133` | `gm.viewCrowdUser` (`int64`) | C→S | `1138/133` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/133` | `gm.viewCrowdUser` (`string`) | S→C | `1138/133` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/134` | `gm.cutAsset` (`gm.Up_CutAsset`) | C→S | `1138/134` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/134` | `gm.cutAsset` (`gm.Dn_CutAsset`) | S→C | `1138/134` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/135` | `gm.addIdolTowerTicket` (`msg.Empty`) | C→S | `1138/135` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/135` | `gm.addIdolTowerTicket` (`uint32`) | S→C | `1138/135` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/136` | `gm.forceOpenServers` (`gm.Uint32`) | C→S | `1138/136` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/136` | `gm.forceOpenServers` (`msg.Empty`) | S→C | `1138/136` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/137` | `gm.idolTowerFinishFloors` (`gm.Up_IdolTowerFinishFloors`) | C→S | `1138/137` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/137` | `gm.idolTowerFinishFloors` (`msg.IdolTowerTrial`) | S→C | `1138/137` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/138` | `gm.setAllSvrOpenTs` (`gm.Int64Sign`) | C→S | `1138/138` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/138` | `gm.setAllSvrOpenTs` (`gm.Empty`) | S→C | `1138/138` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/139` | `gm.removeExplLine` (`uint32`) | C→S | `1138/139` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/139` | `gm.removeExplLine` (`msg.Empty`) | S→C | `1138/139` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/140` | `gm.newReputationTask` (`uint32`) | C→S | `1138/140` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/140` | `gm.newReputationTask` (`msg.Empty`) | S→C | `1138/140` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/141` | `gm.graidForceOpen` (`gm.Uint32`) | C→S | `1138/141` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/141` | `gm.graidForceOpen` (`msg.Empty`) | S→C | `1138/141` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/142` | `gm.finishLineQuests` (`gm.Up_FinishLineQuests`) | C→S | `1138/142` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/142` | `gm.finishLineQuests` (`msg.Empty`) | S→C | `1138/142` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/143` | `gm.battlePassForceOpen` (`gm.Uint32`) | C→S | `1138/143` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/143` | `gm.battlePassForceOpen` (`msg.Empty`) | S→C | `1138/143` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/144` | `gm.removeBtRecordRecommend` (`gm.Up_RemoveBtRecordRecommend`) | C→S | `1138/144` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/144` | `gm.removeBtRecordRecommend` (`msg.Empty`) | S→C | `1138/144` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/145` | `gm.addHeroTrialPoint` (`gm.Up_AddHeroTrialPoint`) | C→S | `1138/145` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/145` | `gm.addHeroTrialPoint` (`uint32`) | S→C | `1138/145` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/146` | `gm.guildBossAddPoint` (`gm.Uint32`) | C→S | `1138/146` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/146` | `gm.guildBossAddPoint` (`msg.Empty`) | S→C | `1138/146` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/147` | `gm.guildBossKill` (`gm.Empty`) | C→S | `1138/147` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/147` | `gm.guildBossKill` (`msg.Empty`) | S→C | `1138/147` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/148` | `gm.crowdNewInstance` (`gm.Up_CrowdNewInstance`) | C→S | `1138/148` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/148` | `gm.crowdNewInstance` (`int64`) | S→C | `1138/148` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/149` | `gm.crowdQueryInstance` (`uint32`) | C→S | `1138/149` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/149` | `gm.crowdQueryInstance` (`gm.Dn_CrowdQueryInstance`) | S→C | `1138/149` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/150` | `gm.crowdJoinInstance` (`gm.Up_CrowdJoinInstance`) | C→S | `1138/150` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/150` | `gm.crowdJoinInstance` (`int64`) | S→C | `1138/150` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/151` | `gm.crowdCloseInstance` (`gm.Up_CrowdCloseInstance`) | C→S | `1138/151` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/151` | `gm.crowdCloseInstance` (`msg.Empty`) | S→C | `1138/151` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/152` | `gm.guildBossModulePoint` (`gm.Up_GuildBossModulePoint`) | C→S | `1138/152` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/152` | `gm.guildBossModulePoint` (`msg.Empty`) | S→C | `1138/152` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/153` | `gm.queryGlobalBtRecordRecommend` (`uint32`) | C→S | `1138/153` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/153` | `gm.queryGlobalBtRecordRecommend` (`gm.Dn_QueryGlobalBtRecordRecommend`) | S→C | `1138/153` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/154` | `gm.mineRefreshWaitAtk` (`msg.Empty`) | C→S | `1138/154` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/154` | `gm.mineRefreshWaitAtk` (`msg.Empty`) | S→C | `1138/154` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/155` | `gm.mineAddToDefPool` (`msg.Empty`) | C→S | `1138/155` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/155` | `gm.mineAddToDefPool` (`msg.MineDefing`) | S→C | `1138/155` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/156` | `gm.guildBossAddBattleCD` (`uint32`) | C→S | `1138/156` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/156` | `gm.guildBossAddBattleCD` (`msg.Empty`) | S→C | `1138/156` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/157` | `gm.mineSetDefEndAfterTs` (`int64`) | C→S | `1138/157` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/157` | `gm.mineSetDefEndAfterTs` (`msg.MineDefing`) | S→C | `1138/157` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/158` | `gm.cloneUsersToGuild` (`uint32`) | C→S | `1138/158` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/158` | `gm.cloneUsersToGuild` (`gm.Dn_CloneUsersToGuild`) | S→C | `1138/158` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/159` | `gm.shareRandomLineup` (`gm.Up_ShareRandomLineup`) | C→S | `1138/159` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/159` | `gm.shareRandomLineup` (`msg.Empty`) | S→C | `1138/159` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/160` | `gm.sendRewardHub` (`gm.Up_SendRewardHub`) | C→S | `1138/160` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/160` | `gm.sendRewardHub` (`msg.Empty`) | S→C | `1138/160` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/161` | `gm.mineChangeAtkingTargetToUid` (`int64`) | C→S | `1138/161` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/161` | `gm.mineChangeAtkingTargetToUid` (`msg.MineAtking`) | S→C | `1138/161` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/162` | `gm.mineClearCD` (`msg.Empty`) | C→S | `1138/162` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/162` | `gm.mineClearCD` (`cs_common.Dn_Mine`) | S→C | `1138/162` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/163` | `gm.mineSetDefHole` (`gm.Up_MineSetDefHole`) | C→S | `1138/163` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/163` | `gm.mineSetDefHole` (`msg.MineDefing`) | S→C | `1138/163` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/164` | `gm.sendDanmaku` (`gm.Up_SendDanmaku`) | C→S | `1138/164` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/164` | `gm.sendDanmaku` (`msg.Empty`) | S→C | `1138/164` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/165` | `gm.mineSetWaitAtkUid` (`gm.Up_MineSetWaitAtkUid`) | C→S | `1138/165` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/165` | `gm.mineSetWaitAtkUid` (`msg.MineWaitAtk`) | S→C | `1138/165` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/166` | `gm.mineSetDef` (`gm.Up_MineSetDef`) | C→S | `1138/166` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/166` | `gm.mineSetDef` (`msg.MineDefing`) | S→C | `1138/166` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/167` | `gm.catchFish` (`gm.Up_CatchFish`) | C→S | `1138/167` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/167` | `gm.catchFish` (`gm.Dn_CatchFish`) | S→C | `1138/167` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/168` | `gm.sweepFishSlot` (`gm.Up_SweepFishSlot`) | C→S | `1138/168` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/168` | `gm.sweepFishSlot` (`gm.Dn_SweepFishSlot`) | S→C | `1138/168` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/169` | `gm.addQuickHisIdle` (`uint32`) | C→S | `1138/169` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/169` | `gm.addQuickHisIdle` (`msg.Empty`) | S→C | `1138/169` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/170` | `gm.guildBossResetReport` (`msg.Empty`) | C→S | `1138/170` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/170` | `gm.guildBossResetReport` (`msg.Empty`) | S→C | `1138/170` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/171` | `gm.setDisasterLevel` (`gm.Up_SetDisasterLevel`) | C→S | `1138/171` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/171` | `gm.setDisasterLevel` (`msg.Empty`) | S→C | `1138/171` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/172` | `gm.finishExplLine` (`uint32`) | C→S | `1138/172` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/172` | `gm.finishExplLine` (`msg.Empty`) | S→C | `1138/172` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/173` | `gm.forceSetStrategy` (`gm.Up_ForceSetStrategy`) | C→S | `1138/173` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/173` | `gm.forceSetStrategy` (`msg.Empty`) | S→C | `1138/173` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/174` | `gm.disableRetro` (`enumx.SeasonType`) | C→S | `1138/174` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/174` | `gm.disableRetro` (`msg.Empty`) | S→C | `1138/174` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/175` | `gm.addFlag` (`gm.Up_AddFlag`) | C→S | `1138/175` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/175` | `gm.addFlag` (`cs_common.Dn_User`) | S→C | `1138/175` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/176` | `gm.finishMiniStory` (`gm.Up_FinishMiniStory`) | C→S | `1138/176` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/176` | `gm.finishMiniStory` (`msg.MiniStory`) | S→C | `1138/176` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/177` | `gm.tycoonAddRecord` (`msg.TycoonRecord`) | C→S | `1138/177` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/177` | `gm.tycoonAddRecord` (`msg.Empty`) | S→C | `1138/177` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/178` | `gm.tycoonSetCoin` (`uint32`) | C→S | `1138/178` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/178` | `gm.tycoonSetCoin` (`msg.Empty`) | S→C | `1138/178` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/179` | `gm.resetFishSlot` (`msg.Empty`) | C→S | `1138/179` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/179` | `gm.resetFishSlot` (`msg.Empty`) | S→C | `1138/179` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/180` | `gm.fillUpCampTalent` (`msg.Empty`) | C→S | `1138/180` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/180` | `gm.fillUpCampTalent` (`msg.Empty`) | S→C | `1138/180` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/181` | `gm.activeRetro` (`enumx.SeasonType`) | C→S | `1138/181` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/181` | `gm.activeRetro` (`msg.Empty`) | S→C | `1138/181` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/182` | `gm.tycoonRoll` (`gm.Up_TycoonRoll`) | C→S | `1138/182` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/182` | `gm.tycoonRoll` (`tycoon.Dn_Roll`) | S→C | `1138/182` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/183` | `gm.catchAllFishes` (`gm.Up_CatchAllFishes`) | C→S | `1138/183` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/183` | `gm.catchAllFishes` (`gm.Dn_CatchAllFishes`) | S→C | `1138/183` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/184` | `gm.setBossRushDamages` (`gm.Up_SetBossRushDamages`) | C→S | `1138/184` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/184` | `gm.setBossRushDamages` (`msg.Empty`) | S→C | `1138/184` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/185` | `gm.removeExplLineBySched` (`uint32`) | C→S | `1138/185` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/185` | `gm.removeExplLineBySched` (`msg.Empty`) | S→C | `1138/185` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/186` | `gm.triggerTavernUpRevival` (`gm.Up_TavernPoolRevival`) | C→S | `1138/186` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/186` | `gm.triggerTavernUpRevival` (`msg.Empty`) | S→C | `1138/186` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/187` | `gm.graidAddTotalAP` (`gm.Uint32`) | C→S | `1138/187` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/187` | `gm.graidAddTotalAP` (`graid.Dn_GRaid`) | S→C | `1138/187` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/188` | `gm.graidAddHeroAP` (`gm.Uint32`) | C→S | `1138/188` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/188` | `gm.graidAddHeroAP` (`graid.Dn_GRaid`) | S→C | `1138/188` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/189` | `gm.tycoonSetBoss` (`gm.Up_TycoonSetBoss`) | C→S | `1138/189` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/189` | `gm.tycoonSetBoss` (`msg.TycoonBoss`) | S→C | `1138/189` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/190` | `gm.guildClearJoinTs` (`msg.Empty`) | C→S | `1138/190` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/190` | `gm.guildClearJoinTs` (`msg.Empty`) | S→C | `1138/190` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/191` | `gm.gridRewardNextWeek` (`gm.Empty`) | C→S | `1138/191` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/191` | `gm.gridRewardNextWeek` (`msg.Empty`) | S→C | `1138/191` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/192` | `gm.gridRewardSet` (`gm.Up_SetGridRewardGrid`) | C→S | `1138/192` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/192` | `gm.gridRewardSet` (`msg.Empty`) | S→C | `1138/192` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/193` | `gm.gridRewardCleanRefreshCnt` (`gm.Empty`) | C→S | `1138/193` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/193` | `gm.gridRewardCleanRefreshCnt` (`gm.Empty`) | S→C | `1138/193` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/194` | `gm.finishDungeonTarget` (`uint32`) | C→S | `1138/194` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/194` | `gm.finishDungeonTarget` (`msg.Empty`) | S→C | `1138/194` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/195` | `gm.addDungeonStrength` (`int32`) | C→S | `1138/195` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/195` | `gm.addDungeonStrength` (`msg.Empty`) | S→C | `1138/195` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/196` | `gm.addDungeonStamina` (`int32`) | C→S | `1138/196` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/196` | `gm.addDungeonStamina` (`msg.Empty`) | S→C | `1138/196` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/197` | `gm.finishCollabSquare` (`gm.Up_FinishCollabSquare`) | C→S | `1138/197` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/197` | `gm.finishCollabSquare` (`gm.Dn_FinishCollabSquare`) | S→C | `1138/197` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/200` | `gm.collabUnlockMap` (`uint32`) | C→S | `1138/200` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/200` | `gm.collabUnlockMap` (`msg.CollabMap`) | S→C | `1138/200` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/201` | `gm.collabFinishMap` (`uint32`) | C→S | `1138/201` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/201` | `gm.collabFinishMap` (`msg.CollabMap`) | S→C | `1138/201` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/202` | `gm.collabSetAttrLv` (`msg.CollabAttr`) | C→S | `1138/202` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/202` | `gm.collabSetAttrLv` (`msg.Empty`) | S→C | `1138/202` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/203` | `gm.collabSetBuffLv` (`msg.CollabBuff`) | C→S | `1138/203` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/203` | `gm.collabSetBuffLv` (`msg.Empty`) | S→C | `1138/203` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/204` | `gm.setTournamentRound` (`uint32`) | C→S | `1138/204` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/204` | `gm.setTournamentRound` (`msg.Empty`) | S→C | `1138/204` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/205` | `gm.setTournamentMonsterID` (`uint32`) | C→S | `1138/205` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/205` | `gm.setTournamentMonsterID` (`msg.Empty`) | S→C | `1138/205` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/206` | `gm.hsCardDraw` (`gm.Up_HSCardDraw`) | C→S | `1138/206` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/206` | `gm.hsCardDraw` (`msg.HSCardDrawLog`) | S→C | `1138/206` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/207` | `gm.hsOnekeyDecos` (`uint32`) | C→S | `1138/207` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/207` | `gm.hsOnekeyDecos` (`msg.HSDecoStorage`) | S→C | `1138/207` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/208` | `gm.hsReview` (`gm.Up_HSReview`) | C→S | `1138/208` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/208` | `gm.hsReview` (`msg.Empty`) | S→C | `1138/208` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/209` | `gm.hsOrderRefresh` (`gm.Up_HSOrderRefresh`) | C→S | `1138/209` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/209` | `gm.hsOrderRefresh` (`msg.HSOrder`) | S→C | `1138/209` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/213` | `gm.resetFightPitCD` (`msg.Empty`) | C→S | `1138/213` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/213` | `gm.resetFightPitCD` (`msg.Empty`) | S→C | `1138/213` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/214` | `gm.hsRefreshCollections` (`gm.Up_HSRefreshCollections`) | C→S | `1138/214` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/214` | `gm.hsRefreshCollections` (`msg.Empty`) | S→C | `1138/214` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/215` | `gm.hsSetEconBuilding` (`gm.Up_HSSetEconBuilding`) | C→S | `1138/215` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/215` | `gm.hsSetEconBuilding` (`msg.Empty`) | S→C | `1138/215` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/216` | `gm.addDarkInvasionThreat` (`gm.Up_AddDarkInvasionThreat`) | C→S | `1138/216` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/216` | `gm.addDarkInvasionThreat` (`msg.DarkInvasion`) | S→C | `1138/216` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/217` | `gm.cleanDarkInvasionMonster` (`gm.Up_CleanDarkInvasionMonster`) | C→S | `1138/217` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/217` | `gm.cleanDarkInvasionMonster` (`msg.DarkInvasion`) | S→C | `1138/217` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/218` | `gm.hsSetBuildingLv` (`gm.Up_HsSetBuildingLv`) | C→S | `1138/218` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/218` | `gm.hsSetBuildingLv` (`msg.Empty`) | S→C | `1138/218` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/219` | `gm.hsReviewOneKey` (`gm.Up_HSReviewOneKey`) | C→S | `1138/219` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/219` | `gm.hsReviewOneKey` (`msg.Empty`) | S→C | `1138/219` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/220` | `gm.revivalSvrStrategy` (`gm.Empty`) | C→S | `1138/220` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/220` | `gm.revivalSvrStrategy` (`gm.Empty`) | S→C | `1138/220` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/221` | `gm.applyAndAcceptVisit` (`int64`) | C→S | `1138/221` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/221` | `gm.applyAndAcceptVisit` (`gm.Empty`) | S→C | `1138/221` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/222` | `gm.cloneGuild` (`msg.Empty`) | C→S | `1138/222` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/222` | `gm.cloneGuild` (`gm.Dn_CloneUsersToGuild`) | S→C | `1138/222` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/223` | `gm.hsHomesteadOneKey` (`uint32`) | C→S | `1138/223` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/223` | `gm.hsHomesteadOneKey` (`msg.Empty`) | S→C | `1138/223` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/224` | `gm.hsVisitOneKey` (`gm.Up_HSVisitOneKey`) | C→S | `1138/224` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/224` | `gm.hsVisitOneKey` (`msg.Empty`) | S→C | `1138/224` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/225` | `gm.hsSpeedupAssistReset` (`msg.Empty`) | C→S | `1138/225` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/225` | `gm.hsSpeedupAssistReset` (`msg.Empty`) | S→C | `1138/225` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/226` | `gm.hsDarkInvasionCloseShield` (`gm.Up_DarkInvasionCloseShield`) | C→S | `1138/226` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/226` | `gm.hsDarkInvasionCloseShield` (`msg.Empty`) | S→C | `1138/226` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/227` | `gm.addImpulseGiftTagged` (`gm.Up_AddImpulseGiftTagged`) | C→S | `1138/227` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/227` | `gm.addImpulseGiftTagged` (`msg.Empty`) | S→C | `1138/227` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/228` | `gm.countdownStart` (`uint32`) | C→S | `1138/228` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/228` | `gm.countdownStart` (`msg.Obj`) | S→C | `1138/228` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/229` | `gm.addBingoUncover` (`uint32`) | C→S | `1138/229` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/229` | `gm.addBingoUncover` (`msg.Empty`) | S→C | `1138/229` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/230` | `gm.addBingoDanmaku` (`msg.Empty`) | C→S | `1138/230` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/230` | `gm.addBingoDanmaku` (`msg.Empty`) | S→C | `1138/230` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/231` | `gm.addHSMidAutumnFlavorRating` (`gm.Up_HSMidAutumnParam`) | C→S | `1138/231` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/231` | `gm.addHSMidAutumnFlavorRating` (`msg.HSMidAutumn`) | S→C | `1138/231` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/232` | `gm.cleanHSMidAutumnMonster` (`int64`) | C→S | `1138/232` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/232` | `gm.cleanHSMidAutumnMonster` (`msg.Empty`) | S→C | `1138/232` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/233` | `gm.setHSMidAutumnChallengeCnt` (`gm.Up_HSMidAutumnParam`) | C→S | `1138/233` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/233` | `gm.setHSMidAutumnChallengeCnt` (`msg.Empty`) | S→C | `1138/233` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/234` | `gm.setHSMidAutumnStartTs` (`gm.Up_HSMidAutumnParam`) | C→S | `1138/234` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/234` | `gm.setHSMidAutumnStartTs` (`msg.Empty`) | S→C | `1138/234` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/235` | `gm.campPetSetLv` (`gm.Up_CampPetSetLv`) | C→S | `1138/235` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/235` | `gm.campPetSetLv` (`msg.Empty`) | S→C | `1138/235` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/236` | `gm.addHSIdleReward` (`uint32`) | C→S | `1138/236` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/236` | `gm.addHSIdleReward` (`msg.Reward`) | S→C | `1138/236` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/237` | `gm.addDeliciousCooking` (`msg.DeliciousCookingCuisine`) | C→S | `1138/237` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/237` | `gm.addDeliciousCooking` (`msg.Empty`) | S→C | `1138/237` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/238` | `gm.startCrisisIncidentPlay` (`gm.Up_StartCrisisIncidentPlay`) | C→S | `1138/238` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/238` | `gm.startCrisisIncidentPlay` (`gm.Dn_StartCrisisIncidentPlay`) | S→C | `1138/238` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/239` | `gm.fightPitBetSendReward` (`uint32`) | C→S | `1138/239` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/239` | `gm.fightPitBetSendReward` (`msg.Empty`) | S→C | `1138/239` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/240` | `gm.progressionBarAdd` (`gm.Up_ProgressionBarAdd`) | C→S | `1138/240` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/240` | `gm.progressionBarAdd` (`msg.Empty`) | S→C | `1138/240` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/241` | `gm.progressionBarSet` (`gm.Up_ProgressionBarSet`) | C→S | `1138/241` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/241` | `gm.progressionBarSet` (`msg.Empty`) | S→C | `1138/241` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/242` | `gm.progressionBarResetAll` (`uint32`) | C→S | `1138/242` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/242` | `gm.progressionBarResetAll` (`msg.Empty`) | S→C | `1138/242` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/243` | `gm.gainAchv` (`uint32`) | C→S | `1138/243` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/243` | `gm.gainAchv` (`msg.Empty`) | S→C | `1138/243` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/244` | `gm.addWzAchvCounter` (`gm.Up_AddWzAchvCounter`) | C→S | `1138/244` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/244` | `gm.addWzAchvCounter` (`msg.Empty`) | S→C | `1138/244` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/245` | `gm.crisisIncidentMonster` (`gm.Up_CrisisIncidentMonster`) | C→S | `1138/245` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/245` | `gm.crisisIncidentMonster` (`gm.Dn_CrisisIncidentMonster`) | S→C | `1138/245` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/246` | `gm.harvestGodAddRecords` (`uint32`) | C→S | `1138/246` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/246` | `gm.harvestGodAddRecords` (`msg.Empty`) | S→C | `1138/246` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/247` | `gm.harvestGodAfterChangeTime` (`msg.Empty`) | C→S | `1138/247` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/247` | `gm.harvestGodAfterChangeTime` (`msg.Empty`) | S→C | `1138/247` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/248` | `gm.setMastery` (`uint32`) | C→S | `1138/248` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/248` | `gm.setMastery` (`msg.Empty`) | S→C | `1138/248` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/249` | `gm.oneKeyWz` (`gm.Empty`) | C→S | `1138/249` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/249` | `gm.oneKeyWz` (`gm.Empty`) | S→C | `1138/249` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/250` | `gm.setCrisisIncident` (`gm.Up_SetCrisisIncident`) | C→S | `1138/250` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/250` | `gm.setCrisisIncident` (`msg.Empty`) | S→C | `1138/250` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/251` | `gm.crisisIncidentKillMonsterOneKey` (`uint32`) | C→S | `1138/251` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/251` | `gm.crisisIncidentKillMonsterOneKey` (`gm.Dn_CrisisIncidentMonster`) | S→C | `1138/251` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/252` | `gm.harvestGodStressFillRecords` (`msg.Empty`) | C→S | `1138/252` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/252` | `gm.harvestGodStressFillRecords` (`msg.Empty`) | S→C | `1138/252` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/253` | `gm.incidentFactionAddContrib` (`gm.Up_IncidentFactionAddContrib`) | C→S | `1138/253` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/253` | `gm.incidentFactionAddContrib` (`msg.Empty`) | S→C | `1138/253` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/254` | `gm.setCreateTs` (`int64`) | C→S | `1138/254` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/254` | `gm.setCreateTs` (`msg.Empty`) | S→C | `1138/254` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/255` | `gm.hsRestore` (`gm.Up_HSRestore`) | C→S | `1138/255` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/255` | `gm.hsRestore` (`msg.Empty`) | S→C | `1138/255` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/256` | `gm.hsTemplateReview` (`gm.Up_HSTemplateReview`) | C→S | `1138/256` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/256` | `gm.hsTemplateReview` (`msg.Empty`) | S→C | `1138/256` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/257` | `gm.templateGenCode` (`uint32`) | C→S | `1138/257` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/257` | `gm.templateGenCode` (`msg.HomesteadTemplateEntry`) | S→C | `1138/257` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/258` | `gm.refreshDreamGod` (`gm.Empty`) | C→S | `1138/258` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/258` | `gm.refreshDreamGod` (`cs_common.Dn_DreamGod`) | S→C | `1138/258` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/259` | `gm.hsAddBuff` (`uint32`) | C→S | `1138/259` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/259` | `gm.hsAddBuff` (`msg.Reward`) | S→C | `1138/259` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/260` | `gm.hsUnlockRegion` (`uint32`) | C→S | `1138/260` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/260` | `gm.hsUnlockRegion` (`msg.Empty`) | S→C | `1138/260` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/261` | `gm.hsEnvelopeNew` (`msg.Empty`) | C→S | `1138/261` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/261` | `gm.hsEnvelopeNew` (`msg.Empty`) | S→C | `1138/261` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/262` | `gm.hsEnvelopeAcc` (`uint32`) | C→S | `1138/262` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/262` | `gm.hsEnvelopeAcc` (`msg.Empty`) | S→C | `1138/262` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/263` | `gm.hsEnvelopeNewInGuilds` (`gm.Up_HsEnvelopeNew`) | C→S | `1138/263` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/263` | `gm.hsEnvelopeNewInGuilds` (`msg.Empty`) | S→C | `1138/263` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/264` | `gm.spellMatrixCreate` (`gm.Up_SpellMatrixCreate`) | C→S | `1138/264` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/264` | `gm.spellMatrixCreate` (`msg.SpellMatrixBook`) | S→C | `1138/264` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/265` | `gm.cleanSpellMatrix` (`uint32`) | C→S | `1138/265` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/265` | `gm.cleanSpellMatrix` (`msg.SpellMatrixBook`) | S→C | `1138/265` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/266` | `gm.cardGameChangeDeckTop` (`msg.CardGameCard`) | C→S | `1138/266` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/266` | `gm.cardGameChangeDeckTop` (`msg.Empty`) | S→C | `1138/266` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/267` | `gm.cardGameChangeCenterCard` (`msg.CardGameCard`) | C→S | `1138/267` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/267` | `gm.cardGameChangeCenterCard` (`msg.Empty`) | S→C | `1138/267` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/268` | `gm.cardGameGetSeatHandCards` (`uint32`) | C→S | `1138/268` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/268` | `gm.cardGameGetSeatHandCards` (`gm.Dn_CardGameGetSeatHandCards`) | S→C | `1138/268` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/269` | `gm.championshipJoin` (`msg.Empty`) | C→S | `1138/269` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/269` | `gm.championshipJoin` (`gm.Dn_CloneUser`) | S→C | `1138/269` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/270` | `gm.championshipDoStage` (`gm.Up_ChampionshipDoStage`) | C→S | `1138/270` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/270` | `gm.championshipDoStage` (`msg.Empty`) | S→C | `1138/270` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/271` | `gm.wzArenaOneKeyFill` (`msg.Empty`) | C→S | `1138/271` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/271` | `gm.wzArenaOneKeyFill` (`gm.Dn_CloneUser`) | S→C | `1138/271` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/272` | `gm.wzArenaForceDoCronAtNoon` (`msg.Empty`) | C→S | `1138/272` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/272` | `gm.wzArenaForceDoCronAtNoon` (`msg.Empty`) | S→C | `1138/272` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/273` | `gm.championshipSendUids` (`msg.Empty`) | C→S | `1138/273` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/273` | `gm.championshipSendUids` (`msg.Empty`) | S→C | `1138/273` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/274` | `gm.championshipMarkStageBattleNotify` (`msg.Empty`) | C→S | `1138/274` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/274` | `gm.championshipMarkStageBattleNotify` (`msg.Empty`) | S→C | `1138/274` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/275` | `gm.setSystemLock` (`bool`) | C→S | `1138/275` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/275` | `gm.setSystemLock` (`msg.Empty`) | S→C | `1138/275` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/276` | `gm.championshipResetPrevStage` (`msg.Empty`) | C→S | `1138/276` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/276` | `gm.championshipResetPrevStage` (`msg.Empty`) | S→C | `1138/276` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/277` | `gm.academyWorldMatch` (`gm.Up_AcademyWorldMatch`) | C→S | `1138/277` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/277` | `gm.academyWorldMatch` (`msg.Empty`) | S→C | `1138/277` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/278` | `gm.academyWorldStartBattle` (`msg.Empty`) | C→S | `1138/278` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/278` | `gm.academyWorldStartBattle` (`msg.Empty`) | S→C | `1138/278` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/279` | `gm.academyWorldDeclare` (`uint32`) | C→S | `1138/279` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/279` | `gm.academyWorldDeclare` (`msg.Empty`) | S→C | `1138/279` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/280` | `gm.academyWorldOccupy` (`uint32`) | C→S | `1138/280` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/280` | `gm.academyWorldOccupy` (`msg.Empty`) | S→C | `1138/280` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/281` | `gm.academyWorldAbandon` (`uint32`) | C→S | `1138/281` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/281` | `gm.academyWorldAbandon` (`msg.Empty`) | S→C | `1138/281` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/282` | `gm.academyWorldSetRankStar` (`uint32`) | C→S | `1138/282` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/282` | `gm.academyWorldSetRankStar` (`msg.Empty`) | S→C | `1138/282` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/283` | `gm.academyWorldAfterChangeTime` (`msg.Empty`) | C→S | `1138/283` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/283` | `gm.academyWorldAfterChangeTime` (`msg.Empty`) | S→C | `1138/283` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/284` | `gm.academyWorldBattlePhaseSettle` (`msg.Empty`) | C→S | `1138/284` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/284` | `gm.academyWorldBattlePhaseSettle` (`msg.Empty`) | S→C | `1138/284` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/285` | `gm.academyWorldSetHonor` (`uint32`) | C→S | `1138/285` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/285` | `gm.academyWorldSetHonor` (`msg.Empty`) | S→C | `1138/285` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/286` | `gm.academyWorldAllMatch` (`msg.Empty`) | C→S | `1138/286` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/286` | `gm.academyWorldAllMatch` (`msg.Empty`) | S→C | `1138/286` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/287` | `gm.guildTopNAvgGs` (`uint32`) | C→S | `1138/287` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/287` | `gm.guildTopNAvgGs` (`uint64`) | S→C | `1138/287` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/288` | `gm.soulLinkPotentialPick` (`gm.Up_SoulLinkPotentialPick`) | C→S | `1138/288` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/288` | `gm.soulLinkPotentialPick` (`msg.CollabSoulLink`) | S→C | `1138/288` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/289` | `gm.setMagicTalentTowerProgress` (`gm.Up_SetMagicTalentTowerProgress`) | C→S | `1138/289` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/289` | `gm.setMagicTalentTowerProgress` (`msg.Empty`) | S→C | `1138/289` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/290` | `gm.setMagicTalentNode` (`uint32`) | C→S | `1138/290` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/290` | `gm.setMagicTalentNode` (`msg.Empty`) | S→C | `1138/290` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/291` | `gm.autoBattleBots` (`gm.Up_AutoBattleBots`) | C→S | `1138/291` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/291` | `gm.autoBattleBots` (`gm.Dn_AutoBattleBots`) | S→C | `1138/291` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/292` | `gm.guildCoopBossAfterChangeTime` (`gm.Empty`) | C→S | `1138/292` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/292` | `gm.guildCoopBossAfterChangeTime` (`msg.Empty`) | S→C | `1138/292` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1000` | `gm.guildWarCreate` (`gm.Empty`) | C→S | `1138/1000` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1000` | `gm.guildWarCreate` (`msg.Empty`) | S→C | `1138/1000` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1001` | `gm.guildWarDefaultTeams` (`gm.Empty`) | C→S | `1138/1001` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1001` | `gm.guildWarDefaultTeams` (`msg.Empty`) | S→C | `1138/1001` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1002` | `gm.guildWarSkipPeriod` (`gm.Int64Sign`) | C→S | `1138/1002` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1002` | `gm.guildWarSkipPeriod` (`msg.Empty`) | S→C | `1138/1002` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1003` | `gm.guildWarDoPair` (`gm.Empty`) | C→S | `1138/1003` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1003` | `gm.guildWarDoPair` (`msg.Empty`) | S→C | `1138/1003` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1004` | `gm.guildWarClearPair` (`gm.Empty`) | C→S | `1138/1004` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1004` | `gm.guildWarClearPair` (`msg.Empty`) | S→C | `1138/1004` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1005` | `gm.guildWarSetTier` (`gm.Up_GuildWarSetTier`) | C→S | `1138/1005` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1005` | `gm.guildWarSetTier` (`msg.Empty`) | S→C | `1138/1005` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1006` | `gm.guildWarCalcLive` (`bool`) | C→S | `1138/1006` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1006` | `gm.guildWarCalcLive` (`msg.Empty`) | S→C | `1138/1006` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1007` | `gm.guildWarOccupyArea` (`gm.Uint32`) | C→S | `1138/1007` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1007` | `gm.guildWarOccupyArea` (`msg.Empty`) | S→C | `1138/1007` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1008` | `gm.guildWarDoBattleCalc` (`gm.Empty`) | C→S | `1138/1008` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1008` | `gm.guildWarDoBattleCalc` (`msg.Empty`) | S→C | `1138/1008` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1009` | `gm.guildWarClearOne` (`gm.Empty`) | C→S | `1138/1009` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1009` | `gm.guildWarClearOne` (`msg.Empty`) | S→C | `1138/1009` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1010` | `gm.guildWarToScheduleStart` (`gm.Empty`) | C→S | `1138/1010` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1010` | `gm.guildWarToScheduleStart` (`msg.Empty`) | S→C | `1138/1010` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1011` | `gm.guildWarSetTeams` (`guild_war.Up_SetTeams`) | C→S | `1138/1011` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1011` | `gm.guildWarSetTeams` (`msg.Empty`) | S→C | `1138/1011` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1012` | `gm.guildWarSetDeploy` (`guild_war.Up_SetTeamDeploy`) | C→S | `1138/1012` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1012` | `gm.guildWarSetDeploy` (`msg.Empty`) | S→C | `1138/1012` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1013` | `gm.guildWarSetPos` (`guild_war.Up_SetPos`) | C→S | `1138/1013` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1013` | `gm.guildWarSetPos` (`msg.Empty`) | S→C | `1138/1013` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1014` | `gm.guildWarSetVanguard` (`guild_war.Up_SetVanguard`) | C→S | `1138/1014` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1014` | `gm.guildWarSetVanguard` (`msg.Empty`) | S→C | `1138/1014` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1015` | `gm.guildWarOpenReport` (`gm.Empty`) | C→S | `1138/1015` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1015` | `gm.guildWarOpenReport` (`msg.Empty`) | S→C | `1138/1015` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1016` | `gm.guildWarSetBonus` (`gm.Up_GuildWarBonus`) | C→S | `1138/1016` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1016` | `gm.guildWarSetBonus` (`msg.Empty`) | S→C | `1138/1016` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1017` | `gm.guildWarCloneUser` (`uint32`) | C→S | `1138/1017` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1017` | `gm.guildWarCloneUser` (`gm.Dn_CloneUser`) | S→C | `1138/1017` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1018` | `gm.guildWarToOneArea` (`uint32`) | C→S | `1138/1018` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1018` | `gm.guildWarToOneArea` (`msg.Empty`) | S→C | `1138/1018` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1019` | `gm.guildWarRandomPictureFramss` (`msg.Empty`) | C→S | `1138/1019` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1019` | `gm.guildWarRandomPictureFramss` (`msg.Empty`) | S→C | `1138/1019` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1020` | `gm.guildWarDoSettle` (`gm.Empty`) | C→S | `1138/1020` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1020` | `gm.guildWarDoSettle` (`msg.Empty`) | S→C | `1138/1020` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1021` | `gm.guildWarOneKey` (`gm.Empty`) | C→S | `1138/1021` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1021` | `gm.guildWarOneKey` (`gm.Empty`) | S→C | `1138/1021` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1022` | `gm.guildWarAddSkirmishPoint` (`uint32`) | C→S | `1138/1022` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1022` | `gm.guildWarAddSkirmishPoint` (`msg.Empty`) | S→C | `1138/1022` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1023` | `gm.guildWarSkirmishTeamsInit` (`msg.Empty`) | C→S | `1138/1023` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1023` | `gm.guildWarSkirmishTeamsInit` (`msg.Empty`) | S→C | `1138/1023` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1024` | `gm.guildWarCloneTeams` (`msg.Empty`) | C→S | `1138/1024` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1024` | `gm.guildWarCloneTeams` (`msg.Empty`) | S→C | `1138/1024` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1025` | `gm.guildWarSkirmishResetCD` (`msg.Empty`) | C→S | `1138/1025` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1025` | `gm.guildWarSkirmishResetCD` (`msg.Empty`) | S→C | `1138/1025` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1026` | `gm.guildWarSkirmishRandom` (`uint32`) | C→S | `1138/1026` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1026` | `gm.guildWarSkirmishRandom` (`msg.Empty`) | S→C | `1138/1026` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1027` | `gm.guildWarSiegeRandom` (`uint32`) | C→S | `1138/1027` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1027` | `gm.guildWarSiegeRandom` (`msg.Empty`) | S→C | `1138/1027` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1028` | `gm.guildWarClearNemesis` (`msg.Empty`) | C→S | `1138/1028` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1028` | `gm.guildWarClearNemesis` (`msg.Empty`) | S→C | `1138/1028` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1029` | `gm.delayDisasterAutoBattle` (`gm.Up_DelayDisasterAutoBattle`) | C→S | `1138/1029` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1029` | `gm.delayDisasterAutoBattle` (`msg.Empty`) | S→C | `1138/1029` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1030` | `gm.guildExchangeSet` (`gm.Up_GuildExchangeSet`) | C→S | `1138/1030` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1030` | `gm.guildExchangeSet` (`msg.GuildExchangeEntry`) | S→C | `1138/1030` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1100` | `gm.harvestGodBossUpdateState` (`gm.Up_HarvestGodBossUpdateState`) | C→S | `1138/1100` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1100` | `gm.harvestGodBossUpdateState` (`msg.Empty`) | S→C | `1138/1100` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1101` | `gm.harvestGodAttackBoss` (`gm.Up_HarvestGodAttackBoss`) | C→S | `1138/1101` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1101` | `gm.harvestGodAttackBoss` (`msg.Empty`) | S→C | `1138/1101` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1102` | `gm.harvestGodResetBoss` (`uint32`) | C→S | `1138/1102` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1102` | `gm.harvestGodResetBoss` (`msg.Empty`) | S→C | `1138/1102` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1103` | `gm.springBusinessResetSellLimit` (`msg.Empty`) | C→S | `1138/1103` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1103` | `gm.springBusinessResetSellLimit` (`msg.Empty`) | S→C | `1138/1103` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1104` | `gm.homesteadEnvelopeReset` (`msg.Empty`) | C→S | `1138/1104` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1104` | `gm.homesteadEnvelopeReset` (`msg.Empty`) | S→C | `1138/1104` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1105` | `gm.guildVaultNewMap` (`msg.Empty`) | C→S | `1138/1105` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1105` | `gm.guildVaultNewMap` (`msg.Empty`) | S→C | `1138/1105` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1106` | `gm.guildVaultUncoverAllCells` (`uint32`) | C→S | `1138/1106` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1106` | `gm.guildVaultUncoverAllCells` (`msg.Empty`) | S→C | `1138/1106` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1107` | `gm.draftForceExit` (`msg.Empty`) | C→S | `1138/1107` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1107` | `gm.draftForceExit` (`msg.Empty`) | S→C | `1138/1107` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1200` | `gm.slgMapResetMap` (`gm.Up_SlgMapResetMap`) | C→S | `1138/1200` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1200` | `gm.slgMapResetMap` (`msg.Empty`) | S→C | `1138/1200` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1201` | `gm.slgMapSetLoc` (`gm.Up_SlgMapSetLoc`) | C→S | `1138/1201` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1201` | `gm.slgMapSetLoc` (`msg.Empty`) | S→C | `1138/1201` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1202` | `gm.slgMapSetPeriod` (`gm.Up_SlgMapSetPeriod`) | C→S | `1138/1202` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1202` | `gm.slgMapSetPeriod` (`msg.Empty`) | S→C | `1138/1202` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1203` | `gm.slgMapSetCamp` (`gm.Up_SlgMapSetCamp`) | C→S | `1138/1203` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1203` | `gm.slgMapSetCamp` (`msg.Empty`) | S→C | `1138/1203` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1204` | `gm.slgMapCreateWithBot` (`gm.Up_SlgMapCreateWithBot`) | C→S | `1138/1204` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1204` | `gm.slgMapCreateWithBot` (`msg.Empty`) | S→C | `1138/1204` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1205` | `gm.slgMapDefaultTeams` (`gm.Up_SlgMapDefaultTeams`) | C→S | `1138/1205` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1205` | `gm.slgMapDefaultTeams` (`msg.Empty`) | S→C | `1138/1205` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1206` | `gm.slgMapJoin` (`gm.Up_SlgMapJoin`) | C→S | `1138/1206` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1206` | `gm.slgMapJoin` (`msg.Empty`) | S→C | `1138/1206` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1207` | `gm.guildWarSignupOneKey` (`msg.Empty`) | C→S | `1138/1207` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1207` | `gm.guildWarSignupOneKey` (`msg.Empty`) | S→C | `1138/1207` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1300` | `gm.guildVSRunWeeklyMatch` (`msg.Empty`) | C→S | `1138/1300` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1300` | `gm.guildVSRunWeeklyMatch` (`msg.Empty`) | S→C | `1138/1300` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1301` | `gm.guildVSDispatchPioneerBattles` (`msg.Empty`) | C→S | `1138/1301` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1301` | `gm.guildVSDispatchPioneerBattles` (`msg.Empty`) | S→C | `1138/1301` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1302` | `gm.guildVSSettleDailyReports` (`msg.Empty`) | C→S | `1138/1302` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1302` | `gm.guildVSSettleDailyReports` (`msg.Empty`) | S→C | `1138/1302` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1303` | `gm.guildVSSettleAllGuilds` (`msg.Empty`) | C→S | `1138/1303` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1303` | `gm.guildVSSettleAllGuilds` (`msg.Empty`) | S→C | `1138/1303` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1304` | `gm.workshopStartRound` (`gm.Up_WorkshopStartRound`) | C→S | `1138/1304` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1304` | `gm.workshopStartRound` (`msg.WorkshopGame`) | S→C | `1138/1304` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1305` | `gm.workshopSettle` (`msg.Empty`) | C→S | `1138/1305` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1305` | `gm.workshopSettle` (`msg.WorkshopSettle`) | S→C | `1138/1305` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1306` | `gm.workshopAddCards` (`gm.Up_WorkshopAddCards`) | C→S | `1138/1306` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1306` | `gm.workshopAddCards` (`msg.WorkshopGame`) | S→C | `1138/1306` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1307` | `gm.setBossRaceRank` (`gm.Up_SetBossRaceRank`) | C→S | `1138/1307` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1307` | `gm.setBossRaceRank` (`msg.Empty`) | S→C | `1138/1307` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1400` | `gm.idleArenaDailyDispatch` (`gm.Empty`) | C→S | `1138/1400` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1400` | `gm.idleArenaDailyDispatch` (`msg.Empty`) | S→C | `1138/1400` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1401` | `gm.idleArenaOneKeyJoin` (`gm.Up_IdleArenaOneKeyJoin`) | C→S | `1138/1401` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1401` | `gm.idleArenaOneKeyJoin` (`msg.Empty`) | S→C | `1138/1401` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1402` | `gm.idleArenaShareBattle` (`gm.Empty`) | C→S | `1138/1402` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1402` | `gm.idleArenaShareBattle` (`msg.Empty`) | S→C | `1138/1402` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1500` | `gm.guildHuntRallyFillUpTimes` (`gm.Empty`) | C→S | `1138/1500` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1500` | `gm.guildHuntRallyFillUpTimes` (`msg.Empty`) | S→C | `1138/1500` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1501` | `gm.guildHuntRallyStartRally` (`gm.Empty`) | C→S | `1138/1501` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1501` | `gm.guildHuntRallyStartRally` (`guild_hunt_rally.Dn_RallyTeam`) | S→C | `1138/1501` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1502` | `gm.guildHuntRallyJoinRally` (`uint32`) | C→S | `1138/1502` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1502` | `gm.guildHuntRallyJoinRally` (`guild_hunt_rally.Dn_RallyTeam`) | S→C | `1138/1502` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1503` | `gm.musicPlayerUnlockAll` (`gm.Empty`) | C→S | `1138/1503` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1503` | `gm.musicPlayerUnlockAll` (`msg.Empty`) | S→C | `1138/1503` | gm | SCHEMA | `cs/gm/gm.proto` |
| `1138/1506` | `gm.gridArenaSettleRound` (`bool`) | C→S | `1138/1506` | gm | SCHEMA | `cs/gm/gm.proto` (hot update 1463096 only) |
| `1138/1506` | `gm.gridArenaSettleRound` (`grid_arena.Dn_Battle`) | S→C | `1138/1506` | gm | SCHEMA | `cs/gm/gm.proto` (hot update 1463096 only) |
| `1138/1507` | `gm.gridArenaRerollSupply` (`gm.Empty`) | C→S | `1138/1507` | gm | SCHEMA | `cs/gm/gm.proto` (hot update 1463096 only) |
| `1138/1507` | `gm.gridArenaRerollSupply` (`msg.GridArenaSupply`) | S→C | `1138/1507` | gm | SCHEMA | `cs/gm/gm.proto` (hot update 1463096 only) |
| `1138/1508` | `gm.gridArenaAddHero` (`gm.Up_GridArenaAddHero`) | C→S | `1138/1508` | gm | SCHEMA | `cs/gm/gm.proto` (hot update 1463096 only) |
| `1138/1508` | `gm.gridArenaAddHero` (`msg.GridArenaTour`) | S→C | `1138/1508` | gm | SCHEMA | `cs/gm/gm.proto` (hot update 1463096 only) |
| `1138/1509` | `gm.gridArenaViewWeights` (`gm.Empty`) | C→S | `1138/1509` | gm | SCHEMA | `cs/gm/gm.proto` (hot update 1463096 only) |
| `1138/1509` | `gm.gridArenaViewWeights` (`gm.Dn_GridArenaViewWeights`) | S→C | `1138/1509` | gm | SCHEMA | `cs/gm/gm.proto` (hot update 1463096 only) |
| `1138/1510` | `gm.gridArenaAddChallenge` (`uint32`) | C→S | `1138/1510` | gm | SCHEMA | `cs/gm/gm.proto` (hot update 1463096 only) |
| `1138/1510` | `gm.gridArenaAddChallenge` (`msg.CD`) | S→C | `1138/1510` | gm | SCHEMA | `cs/gm/gm.proto` (hot update 1463096 only) |
| `1139/1` | `guild_vote.openPanel` (`guild_vote.Up_OpenPanel`) | C→S | `1139/1` | guild_vote | SCHEMA | `cs/guild_vote/guild_vote.proto` |
| `1139/1` | `guild_vote.openPanel` (`guild_vote.Dn_OpenPanel`) | S→C | `1139/1` | guild_vote | SCHEMA | `cs/guild_vote/guild_vote.proto` |
| `1139/2` | `guild_vote.vote` (`guild_vote.Up_Vote`) | C→S | `1139/2` | guild_vote | SCHEMA | `cs/guild_vote/guild_vote.proto` |
| `1139/2` | `guild_vote.vote` (`guild_vote.Dn_Vote`) | S→C | `1139/2` | guild_vote | SCHEMA | `cs/guild_vote/guild_vote.proto` |
| `1139/3` | `guild_vote.managerSet` (`guild_vote.Up_ManagerSet`) | C→S | `1139/3` | guild_vote | SCHEMA | `cs/guild_vote/guild_vote.proto` |
| `1139/3` | `guild_vote.managerSet` (`msg.Empty`) | S→C | `1139/3` | guild_vote | SCHEMA | `cs/guild_vote/guild_vote.proto` |
| `1140/1` | `hs_mid_autumn.openPanel` (`msg.Empty`) | C→S | `1140/1` | hs_mid_autumn | SCHEMA | `cs/hs_mid_autumn/hs_mid_autumn.proto` |
| `1140/1` | `hs_mid_autumn.openPanel` (`hs_mid_autumn.Dn_OpenPanel`) | S→C | `1140/1` | hs_mid_autumn | SCHEMA | `cs/hs_mid_autumn/hs_mid_autumn.proto` |
| `1140/2` | `hs_mid_autumn.query` (`int64`) | C→S | `1140/2` | hs_mid_autumn | SCHEMA | `cs/hs_mid_autumn/hs_mid_autumn.proto` |
| `1140/2` | `hs_mid_autumn.query` (`cs_common.Dn_HSMidAutumn`) | S→C | `1140/2` | hs_mid_autumn | SCHEMA | `cs/hs_mid_autumn/hs_mid_autumn.proto` |
| `1140/3` | `hs_mid_autumn.autoBattle` (`hs_mid_autumn.Up_AutoBattle`) | C→S | `1140/3` | hs_mid_autumn | SCHEMA | `cs/hs_mid_autumn/hs_mid_autumn.proto` |
| `1140/3` | `hs_mid_autumn.autoBattle` (`hs_mid_autumn.Dn_AutoBattle`) | S→C | `1140/3` | hs_mid_autumn | SCHEMA | `cs/hs_mid_autumn/hs_mid_autumn.proto` |
| `1140/4` | `hs_mid_autumn.feed` (`hs_mid_autumn.Up_Feed`) | C→S | `1140/4` | hs_mid_autumn | SCHEMA | `cs/hs_mid_autumn/hs_mid_autumn.proto` |
| `1140/4` | `hs_mid_autumn.feed` (`hs_mid_autumn.Dn_Feed`) | S→C | `1140/4` | hs_mid_autumn | SCHEMA | `cs/hs_mid_autumn/hs_mid_autumn.proto` |
| `1141/1` | `retro.activate` (`enumx.SeasonType`) | C→S | `1141/1` | retro | SCHEMA | `cs/retro/retro.proto` |
| `1141/1` | `retro.activate` (`cs_common.Dn_ZoneGroup`) | S→C | `1141/1` | retro | SCHEMA | `cs/retro/retro.proto` |
| `1141/2` | `retro.choseRetro` (`enumx.SeasonType`) | C→S | `1141/2` | retro | SCHEMA | `cs/retro/retro.proto` |
| `1141/2` | `retro.choseRetro` (`retro.Dn_ChosenRetro`) | S→C | `1141/2` | retro | SCHEMA | `cs/retro/retro.proto` |
| `1142/1` | `music_player.openPanel` (`msg.Empty`) | C→S | `1142/1` | music_player | SCHEMA | `cs/music_player/music_player.proto` |
| `1142/1` | `music_player.openPanel` (`music_player.Dn_OpenPanel`) | S→C | `1142/1` | music_player | SCHEMA | `cs/music_player/music_player.proto` |
| `1142/2` | `music_player.setPlaylist` (`music_player.Up_SetPlaylist`) | C→S | `1142/2` | music_player | SCHEMA | `cs/music_player/music_player.proto` |
| `1142/2` | `music_player.setPlaylist` (`msg.Empty`) | S→C | `1142/2` | music_player | SCHEMA | `cs/music_player/music_player.proto` |
| `1142/3` | `music_player.changePlayMode` (`music_player.Up_SetPlayMode`) | C→S | `1142/3` | music_player | SCHEMA | `cs/music_player/music_player.proto` |
| `1142/3` | `music_player.changePlayMode` (`msg.Empty`) | S→C | `1142/3` | music_player | SCHEMA | `cs/music_player/music_player.proto` |
| `1143/1` | `stage.openPanel` (`msg.Empty`) | C→S | `1143/1` | stage | DECODED | `cs/stage/stage.proto`; decoded: yes |
| `1143/1` | `stage.openPanel` (`stage.Dn_OpenPanel`) | S→C | `1143/1` | stage | DECODED | `cs/stage/stage.proto`; decoded: yes |
| `1143/2` | `stage.startBattleRound` (`cs_common.Up_StartBattleRound`) | C→S | `1143/2` | stage | IMPLEMENTED | `cs/stage/stage.proto`; SRV-16: `gamelab/server/handlers/stage.py`, reply built by `gamelab/server/battle.py`; 28 of 29 captured start replies equal the server's, the one difference `influenceID` alone (MEASURED, `tools.check_stage`); client reads `id`, `roundID`, `roundData.groupID` (READ IN CODE, hu_game_module3.lua 155166-155257, hu_game_common2.lua 229891-229930); see [server README](../server/README.md#campaign-battle); decoded: yes |
| `1143/2` | `stage.startBattleRound` (`cs_common.Dn_StartBattleRound`) | S→C | `1143/2` | stage | IMPLEMENTED | `cs/stage/stage.proto`; SRV-16: `gamelab/server/handlers/stage.py`, reply built by `gamelab/server/battle.py`; 28 of 29 captured start replies equal the server's, the one difference `influenceID` alone (MEASURED, `tools.check_stage`); client reads `id`, `roundID`, `roundData.groupID` (READ IN CODE, hu_game_module3.lua 155166-155257, hu_game_common2.lua 229891-229930); see [server README](../server/README.md#campaign-battle); decoded: yes |
| `1143/3` | `stage.endBattle` (`cs_common.Up_EndBattle`) | C→S | `1143/3` | stage | IMPLEMENTED | `cs/stage/stage.proto`; SRV-16: `gamelab/server/handlers/stage.py`; the engine decides, a disagreement is `BtCheckFailed` 42003; 2 of 2 captured end exchanges answered as the server did, 20 of 20 rebuilt input rounds equal the server's for the config parts, and the round built from the client's formation equals the server's echoed input in 1 of 1 for the team order (MEASURED, `tools.check_stage`); inner `endBattle` always set (READ IN CODE, hu_game_module3.lua 155322-155413); see [server README](../server/README.md#campaign-battle); decoded: yes |
| `1143/3` | `stage.endBattle` (`stage.Dn_EndBattle`) | S→C | `1143/3` | stage | IMPLEMENTED | `cs/stage/stage.proto`; SRV-16: `gamelab/server/handlers/stage.py`; the engine decides, a disagreement is `BtCheckFailed` 42003; 2 of 2 captured end exchanges answered as the server did, 20 of 20 rebuilt input rounds equal the server's for the config parts, and the round built from the client's formation equals the server's echoed input in 1 of 1 for the team order (MEASURED, `tools.check_stage`); inner `endBattle` always set (READ IN CODE, hu_game_module3.lua 155322-155413); see [server README](../server/README.md#campaign-battle); decoded: yes |
| `1143/4` | `stage.recvPointReward` (`stage.Up_RecvPointReward`) | C→S | `1143/4` | stage | SCHEMA | `cs/stage/stage.proto` |
| `1143/4` | `stage.recvPointReward` (`stage.Dn_RecvPointReward`) | S→C | `1143/4` | stage | SCHEMA | `cs/stage/stage.proto` |
| `1143/5` | `stage.openFriendAndGuildPanel` (`stage.Up_OpenFriendAndGuildPanel`) | C→S | `1143/5` | stage | SCHEMA | `cs/stage/stage.proto` |
| `1143/5` | `stage.openFriendAndGuildPanel` (`stage.Dn_OpenFriendAndGuildPanel`) | S→C | `1143/5` | stage | SCHEMA | `cs/stage/stage.proto` |
| `1143/6` | `stage.openEndLessPanel` (`stage.Up_OpenEndLessPanel`) | C→S | `1143/6` | stage | DECODED | `cs/stage/stage.proto`; decoded: yes |
| `1143/6` | `stage.openEndLessPanel` (`cs_common.Dn_StageEndLessPanel`) | S→C | `1143/6` | stage | DECODED | `cs/stage/stage.proto`; decoded: yes |
| `1143/7` | `stage.battleBackstage` (`cs_common.Up_AutoBattle`) | C→S | `1143/7` | stage | SCHEMA | `cs/stage/stage.proto` |
| `1143/7` | `stage.battleBackstage` (`msg.Empty`) | S→C | `1143/7` | stage | SCHEMA | `cs/stage/stage.proto` |
| `1143/8` | `stage.recvEndlessReward` (`stage.Up_RecvEndlessReward`) | C→S | `1143/8` | stage | SCHEMA | `cs/stage/stage.proto` |
| `1143/8` | `stage.recvEndlessReward` (`stage.Dn_RecvEndlessReward`) | S→C | `1143/8` | stage | SCHEMA | `cs/stage/stage.proto` |
| `1143/9` | `stage.overwhelm` (`uint32`) | C→S | `1143/9` | stage | SCHEMA | `cs/stage/stage.proto` |
| `1143/9` | `stage.overwhelm` (`msg.Empty`) | S→C | `1143/9` | stage | SCHEMA | `cs/stage/stage.proto` |
| `1143/10` | `stage.recvProgressReward` (`msg.Empty`) | C→S | `1143/10` | stage | SCHEMA | `cs/stage/stage.proto` |
| `1143/10` | `stage.recvProgressReward` (`stage.Dn_RecvProgressReward`) | S→C | `1143/10` | stage | SCHEMA | `cs/stage/stage.proto` |
| `1144/1` | `monthly_card.recvReward` (`monthly_card.Up_RecvReward`) | C→S | `1144/1` | monthly_card | SCHEMA | `cs/monthly_card/monthly_card.proto` |
| `1144/1` | `monthly_card.recvReward` (`monthly_card.Dn_RecvReward`) | S→C | `1144/1` | monthly_card | SCHEMA | `cs/monthly_card/monthly_card.proto` |
| `1145/1` | `boost.request` (`msg.BoostKeyParam`) | C→S | `1145/1` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/1` | `boost.request` (`boost.Dn_Request`) | S→C | `1145/1` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/2` | `boost.queryBattles` (`msg.BoostKey`) | C→S | `1145/2` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/2` | `boost.queryBattles` (`uint32`) | S→C | `1145/2` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/3` | `boost.cancel` (`msg.BoostKey`) | C→S | `1145/3` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/3` | `boost.cancel` (`msg.Empty`) | S→C | `1145/3` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/4` | `boost.finish` (`msg.BoostKey`) | C→S | `1145/4` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/4` | `boost.finish` (`boost.Dn_Finish`) | S→C | `1145/4` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/5` | `boost.queryUserInfo` (`boost.Up_QueryUserInfo`) | C→S | `1145/5` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/5` | `boost.queryUserInfo` (`cs_common.Dn_BattleUser`) | S→C | `1145/5` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/6` | `boost.startBattle` (`boost.Up_StartBattle`) | C→S | `1145/6` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/6` | `boost.startBattle` (`cs_common.Dn_StartBattle`) | S→C | `1145/6` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/7` | `boost.startBattleRound` (`boost.Up_StartBattleRound`) | C→S | `1145/7` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/7` | `boost.startBattleRound` (`cs_common.Dn_StartBattleRound`) | S→C | `1145/7` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/8` | `boost.endBattle` (`boost.Up_EndBattle`) | C→S | `1145/8` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/8` | `boost.endBattle` (`boost.Dn_EndBattle`) | S→C | `1145/8` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/9` | `boost.queryStageRecords` (`boost.Up_QueryStageRecords`) | C→S | `1145/9` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/9` | `boost.queryStageRecords` (`boost.Dn_QueryStageRecords`) | S→C | `1145/9` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/10` | `boost.queryParam` (`boost.Up_QueryParam`) | C→S | `1145/10` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1145/10` | `boost.queryParam` (`msg.BoostParam`) | S→C | `1145/10` | boost | SCHEMA | `cs/boost/boost.proto` |
| `1146/1` | `tavern.openPanel` (`msg.Empty`) | C→S | `1146/1` | tavern | DECODED | `cs/tavern/tavern.proto`; decoded: yes |
| `1146/1` | `tavern.openPanel` (`tavern.Dn_OpenPanel`) | S→C | `1146/1` | tavern | DECODED | `cs/tavern/tavern.proto`; decoded: yes |
| `1146/2` | `tavern.draw` (`tavern.Up_Draw`) | C→S | `1146/2` | tavern | SCHEMA | `cs/tavern/tavern.proto` |
| `1146/2` | `tavern.draw` (`tavern.Dn_Draw`) | S→C | `1146/2` | tavern | SCHEMA | `cs/tavern/tavern.proto` |
| `1146/3` | `tavern.setWish` (`msg.TavernWish`) | C→S | `1146/3` | tavern | SCHEMA | `cs/tavern/tavern.proto` |
| `1146/3` | `tavern.setWish` (`msg.Empty`) | S→C | `1146/3` | tavern | SCHEMA | `cs/tavern/tavern.proto` |
| `1147/1` | `revival_svr.openPanel` (`msg.Empty`) | C→S | `1147/1` | revival_svr | SCHEMA | `cs/revival_svr/revival_svr.proto` |
| `1147/1` | `revival_svr.openPanel` (`revival_svr.Dn_OpenPanel`) | S→C | `1147/1` | revival_svr | SCHEMA | `cs/revival_svr/revival_svr.proto` |
| `1147/2` | `revival_svr.querySvrs` (`msg.Empty`) | C→S | `1147/2` | revival_svr | SCHEMA | `cs/revival_svr/revival_svr.proto` |
| `1147/2` | `revival_svr.querySvrs` (`revival_svr.Dn_QuerySvrs`) | S→C | `1147/2` | revival_svr | SCHEMA | `cs/revival_svr/revival_svr.proto` |
| `1147/3` | `revival_svr.choose` (`revival_svr.Up_Choose`) | C→S | `1147/3` | revival_svr | SCHEMA | `cs/revival_svr/revival_svr.proto` |
| `1147/3` | `revival_svr.choose` (`msg.Empty`) | S→C | `1147/3` | revival_svr | SCHEMA | `cs/revival_svr/revival_svr.proto` |
| `1147/4` | `revival_svr.giveUp` (`msg.Empty`) | C→S | `1147/4` | revival_svr | SCHEMA | `cs/revival_svr/revival_svr.proto` |
| `1147/4` | `revival_svr.giveUp` (`msg.Empty`) | S→C | `1147/4` | revival_svr | SCHEMA | `cs/revival_svr/revival_svr.proto` |
| `1148/1` | `item.compose` (`item.Up_Compose`) | C→S | `1148/1` | item | SCHEMA | `cs/item/item.proto` |
| `1148/1` | `item.compose` (`item.Dn_Compose`) | S→C | `1148/1` | item | SCHEMA | `cs/item/item.proto` |
| `1148/2` | `item.unpack` (`item.Up_Unpack`) | C→S | `1148/2` | item | SCHEMA | `cs/item/item.proto` |
| `1148/2` | `item.unpack` (`msg.CostReward`) | S→C | `1148/2` | item | SCHEMA | `cs/item/item.proto` |
| `1148/3` | `item.choose` (`item.Up_Choose`) | C→S | `1148/3` | item | SCHEMA | `cs/item/item.proto` |
| `1148/3` | `item.choose` (`msg.CostReward`) | S→C | `1148/3` | item | SCHEMA | `cs/item/item.proto` |
| `1149/1` | `custom_trial.openPanel` (`msg.Empty`) | C→S | `1149/1` | custom_trial | SCHEMA | `cs/custom_trial/custom_trial.proto` |
| `1149/1` | `custom_trial.openPanel` (`custom_trial.Dn_OpenPanel`) | S→C | `1149/1` | custom_trial | SCHEMA | `cs/custom_trial/custom_trial.proto` |
| `1149/2` | `custom_trial.startBattle` (`custom_trial.Up_StartBattle`) | C→S | `1149/2` | custom_trial | SCHEMA | `cs/custom_trial/custom_trial.proto` |
| `1149/2` | `custom_trial.startBattle` (`cs_common.Dn_StartBattle`) | S→C | `1149/2` | custom_trial | SCHEMA | `cs/custom_trial/custom_trial.proto` |
| `1149/3` | `custom_trial.endBattle` (`cs_common.Up_EndBattle`) | C→S | `1149/3` | custom_trial | SCHEMA | `cs/custom_trial/custom_trial.proto` |
| `1149/3` | `custom_trial.endBattle` (`custom_trial.Dn_EndBattle`) | S→C | `1149/3` | custom_trial | SCHEMA | `cs/custom_trial/custom_trial.proto` |
| `1150/1` | `growth.recvMainGroupFinalReward` (`uint32`) | C→S | `1150/1` | growth | SCHEMA | `cs/growth/growth.proto` |
| `1150/1` | `growth.recvMainGroupFinalReward` (`msg.Reward`) | S→C | `1150/1` | growth | SCHEMA | `cs/growth/growth.proto` |
| `1151/1` | `reputation.openPanel` (`msg.Empty`) | C→S | `1151/1` | reputation | SCHEMA | `cs/reputation/reputation.proto` |
| `1151/1` | `reputation.openPanel` (`reputation.Dn_OpenPanel`) | S→C | `1151/1` | reputation | SCHEMA | `cs/reputation/reputation.proto` |
| `1151/2` | `reputation.recvReward` (`uint32`) | C→S | `1151/2` | reputation | SCHEMA | `cs/reputation/reputation.proto` |
| `1151/2` | `reputation.recvReward` (`reputation.Dn_RecvReward`) | S→C | `1151/2` | reputation | SCHEMA | `cs/reputation/reputation.proto` |
| `1152/1` | `social.openUserDetailPanel` (`int64`) | C→S | `1152/1` | social | SCHEMA | `cs/social/social.proto` |
| `1152/1` | `social.openUserDetailPanel` (`social.Dn_OpenUserDetailPanel`) | S→C | `1152/1` | social | SCHEMA | `cs/social/social.proto` |
| `1152/2` | `social.queryUSummaryList` (`social.Up_QueryUSummaryList`) | C→S | `1152/2` | social | DECODED | `cs/social/social.proto`; decoded: yes |
| `1152/2` | `social.queryUSummaryList` (`social.Dn_QueryUSummaryList`) | S→C | `1152/2` | social | DECODED | `cs/social/social.proto`; decoded: yes |
| `1152/3` | `social.complain` (`social.Up_Complain`) | C→S | `1152/3` | social | SCHEMA | `cs/social/social.proto` |
| `1152/3` | `social.complain` (`msg.Empty`) | S→C | `1152/3` | social | SCHEMA | `cs/social/social.proto` |
| `1152/4` | `social.gainBehaviourCoin` (`uint32`) | C→S | `1152/4` | social | SCHEMA | `cs/social/social.proto` |
| `1152/4` | `social.gainBehaviourCoin` (`social.Dn_GainBehaviourCoin`) | S→C | `1152/4` | social | SCHEMA | `cs/social/social.proto` |
| `1152/5` | `social.shareSocialMedia` (`enumx.ShareSocialMediaAction`) | C→S | `1152/5` | social | SCHEMA | `cs/social/social.proto` |
| `1152/5` | `social.shareSocialMedia` (`social.Dn_ShareSocialMedia`) | S→C | `1152/5` | social | SCHEMA | `cs/social/social.proto` |
| `1152/6` | `social.likeDualCapture` (`social.Up_Like`) | C→S | `1152/6` | social | SCHEMA | `cs/social/social.proto` |
| `1152/6` | `social.likeDualCapture` (`msg.Empty`) | S→C | `1152/6` | social | SCHEMA | `cs/social/social.proto` |
| `1152/7` | `social.unlikeDualCapture` (`int64`) | C→S | `1152/7` | social | SCHEMA | `cs/social/social.proto` |
| `1152/7` | `social.unlikeDualCapture` (`msg.Empty`) | S→C | `1152/7` | social | SCHEMA | `cs/social/social.proto` |
| `1152/8` | `social.queryLike` (`enumx.SocialLikeMode`) | C→S | `1152/8` | social | SCHEMA | `cs/social/social.proto` |
| `1152/8` | `social.queryLike` (`social.Dn_QueryLike`) | S→C | `1152/8` | social | SCHEMA | `cs/social/social.proto` |
| `1152/9` | `social.finishBehavior` (`uint32`) | C→S | `1152/9` | social | SCHEMA | `cs/social/social.proto` |
| `1152/9` | `social.finishBehavior` (`msg.Empty`) | S→C | `1152/9` | social | SCHEMA | `cs/social/social.proto` |
| `1152/10` | `social.queryLikeRecords` (`enumx.SocialLikeMode`) | C→S | `1152/10` | social | SCHEMA | `cs/social/social.proto` |
| `1152/10` | `social.queryLikeRecords` (`social.Dn_QueryLikeRecords`) | S→C | `1152/10` | social | SCHEMA | `cs/social/social.proto` |
| `1152/11` | `social.queryUAndHSSummaryList` (`social.Up_QueryUAndHSSummaryList`) | C→S | `1152/11` | social | SCHEMA | `cs/social/social.proto` |
| `1152/11` | `social.queryUAndHSSummaryList` (`social.Dn_QueryUAndHSSummaryList`) | S→C | `1152/11` | social | SCHEMA | `cs/social/social.proto` |
| `1153/1` | `risk.queryYiDunConfig` (`string`) | C→S | `1153/1` | risk | SCHEMA | `cs/risk/risk.proto` |
| `1153/1` | `risk.queryYiDunConfig` (`string`) | S→C | `1153/1` | risk | SCHEMA | `cs/risk/risk.proto` |
| `1153/2` | `risk.reportYiDunToken` (`string`) | C→S | `1153/2` | risk | SCHEMA | `cs/risk/risk.proto` |
| `1153/2` | `risk.reportYiDunToken` (`msg.Empty`) | S→C | `1153/2` | risk | SCHEMA | `cs/risk/risk.proto` |
| `1154/1` | `msg_board.queryMessages` (`msg_board.Up_QueryMessage`) | C→S | `1154/1` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/1` | `msg_board.queryMessages` (`msg_board.Dn_QueryMessage`) | S→C | `1154/1` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/2` | `msg_board.queryTopic` (`msg_board.TopicType`) | C→S | `1154/2` | msg_board | DECODED | `cs/msg_board/msg_board.proto`; decoded: yes |
| `1154/2` | `msg_board.queryTopic` (`msg_board.Dn_QueryTopic`) | S→C | `1154/2` | msg_board | DECODED | `cs/msg_board/msg_board.proto`; decoded: yes |
| `1154/3` | `msg_board.querySelf` (`msg_board.Up_QuerySelf`) | C→S | `1154/3` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/3` | `msg_board.querySelf` (`msg_board.Dn_QuerySelf`) | S→C | `1154/3` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/4` | `msg_board.create` (`msg_board.Up_CreateComment`) | C→S | `1154/4` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/4` | `msg_board.create` (`msg_board.Dn_CreateComment`) | S→C | `1154/4` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/5` | `msg_board.edit` (`msg_board.Up_EditComment`) | C→S | `1154/5` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/5` | `msg_board.edit` (`msg_board.Comment`) | S→C | `1154/5` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/6` | `msg_board.delete` (`string`) | C→S | `1154/6` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/6` | `msg_board.delete` (`msg.Empty`) | S→C | `1154/6` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/7` | `msg_board.like` (`string`) | C→S | `1154/7` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/7` | `msg_board.like` (`msg_board.Dn_LikeComment`) | S→C | `1154/7` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/8` | `msg_board.cancelLike` (`string`) | C→S | `1154/8` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/8` | `msg_board.cancelLike` (`msg.Empty`) | S→C | `1154/8` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/9` | `msg_board.report` (`string`) | C→S | `1154/9` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/9` | `msg_board.report` (`msg.Empty`) | S→C | `1154/9` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/10` | `msg_board.pin` (`msg_board.Up_PinOrUnpin`) | C→S | `1154/10` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/10` | `msg_board.pin` (`msg.Empty`) | S→C | `1154/10` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/11` | `msg_board.unpin` (`msg_board.Up_PinOrUnpin`) | C→S | `1154/11` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1154/11` | `msg_board.unpin` (`msg.Empty`) | S→C | `1154/11` | msg_board | SCHEMA | `cs/msg_board/msg_board.proto` |
| `1155/1` | `anniversary_celebration.openPanel` (`msg.Empty`) | C→S | `1155/1` | anniversary_celebration | SCHEMA | `cs/anniversary_celebration/anniversary_celebration.proto` |
| `1155/1` | `anniversary_celebration.openPanel` (`anniversary_celebration.Dn_OpenPanel`) | S→C | `1155/1` | anniversary_celebration | SCHEMA | `cs/anniversary_celebration/anniversary_celebration.proto` |
| `1155/2` | `anniversary_celebration.active` (`msg.Empty`) | C→S | `1155/2` | anniversary_celebration | SCHEMA | `cs/anniversary_celebration/anniversary_celebration.proto` |
| `1155/2` | `anniversary_celebration.active` (`msg.Empty`) | S→C | `1155/2` | anniversary_celebration | SCHEMA | `cs/anniversary_celebration/anniversary_celebration.proto` |
| `1155/3` | `anniversary_celebration.writeLetter` (`msg.AnniversaryCelebrationLetter`) | C→S | `1155/3` | anniversary_celebration | SCHEMA | `cs/anniversary_celebration/anniversary_celebration.proto` |
| `1155/3` | `anniversary_celebration.writeLetter` (`anniversary_celebration.Dn_WriteLetter`) | S→C | `1155/3` | anniversary_celebration | SCHEMA | `cs/anniversary_celebration/anniversary_celebration.proto` |
| `1155/4` | `anniversary_celebration.recvActiveReward` (`uint32`) | C→S | `1155/4` | anniversary_celebration | SCHEMA | `cs/anniversary_celebration/anniversary_celebration.proto` |
| `1155/4` | `anniversary_celebration.recvActiveReward` (`msg.Reward`) | S→C | `1155/4` | anniversary_celebration | SCHEMA | `cs/anniversary_celebration/anniversary_celebration.proto` |
| `1155/5` | `anniversary_celebration.startDanceParty` (`uint32`) | C→S | `1155/5` | anniversary_celebration | SCHEMA | `cs/anniversary_celebration/anniversary_celebration.proto` |
| `1155/5` | `anniversary_celebration.startDanceParty` (`cs_common.Dn_DanceParty`) | S→C | `1155/5` | anniversary_celebration | SCHEMA | `cs/anniversary_celebration/anniversary_celebration.proto` |
| `1156/1` | `ep.oneKeyUpgrade` (`msg.Empty`) | C→S | `1156/1` | ep | SCHEMA | `cs/ep/ep.proto` |
| `1156/1` | `ep.oneKeyUpgrade` (`ep.Dn_OneKeyUpgrade`) | S→C | `1156/1` | ep | SCHEMA | `cs/ep/ep.proto` |
| `1156/2` | `ep.enterEp` (`msg.Empty`) | C→S | `1156/2` | ep | SCHEMA | `cs/ep/ep.proto` |
| `1156/2` | `ep.enterEp` (`ep.Dn_EnterEp`) | S→C | `1156/2` | ep | SCHEMA | `cs/ep/ep.proto` |
| `1156/3` | `ep.clickEpWindow` (`msg.Empty`) | C→S | `1156/3` | ep | SCHEMA | `cs/ep/ep.proto` |
| `1156/3` | `ep.clickEpWindow` (`msg.Empty`) | S→C | `1156/3` | ep | SCHEMA | `cs/ep/ep.proto` |
| `1157/2` | `homestead.enter` (`uint32`) | C→S | `1157/2` | homestead | IMPLEMENTED | `cs/homestead/homestead.proto`; placeholder (empty reply, a captured reply outranks it), `gamelab/server/handlers/homestead.py` (SRV-12); request seen in an emulator run; decoded: yes |
| `1157/2` | `homestead.enter` (`homestead.Dn_Enter`) | S→C | `1157/2` | homestead | IMPLEMENTED | `cs/homestead/homestead.proto`; placeholder (empty reply, a captured reply outranks it), `gamelab/server/handlers/homestead.py` (SRV-12); request seen in an emulator run; decoded: yes |
| `1157/3` | `homestead.query` (`uint32`) | C→S | `1157/3` | homestead | DECODED | `cs/homestead/homestead.proto`; decoded: yes |
| `1157/3` | `homestead.query` (`homestead.Dn_Query`) | S→C | `1157/3` | homestead | DECODED | `cs/homestead/homestead.proto`; decoded: yes |
| `1157/4` | `homestead.edit` (`homestead.Up_EditEntity`) | C→S | `1157/4` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/4` | `homestead.edit` (`homestead.Dn_EditEntity`) | S→C | `1157/4` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/5` | `homestead.expandRegion` (`uint32`) | C→S | `1157/5` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/5` | `homestead.expandRegion` (`homestead.Dn_ExpandRegion`) | S→C | `1157/5` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/6` | `homestead.build` (`msg.HSEntityBase`) | C→S | `1157/6` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/6` | `homestead.build` (`homestead.Dn_Build`) | S→C | `1157/6` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/8` | `homestead.upgrade` (`homestead.Up_Upgrade`) | C→S | `1157/8` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/8` | `homestead.upgrade` (`homestead.Dn_Upgrade`) | S→C | `1157/8` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/9` | `homestead.confirmUpgrade` (`uint32`) | C→S | `1157/9` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/9` | `homestead.confirmUpgrade` (`homestead.Dn_ConfirmUpgrade`) | S→C | `1157/9` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/10` | `homestead.finishUpgrade` (`homestead.Up_FinishUpgrade`) | C→S | `1157/10` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/10` | `homestead.finishUpgrade` (`homestead.Dn_FinishUpgrade`) | S→C | `1157/10` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/11` | `homestead.speedUpgrade` (`homestead.Up_SpeedUpgrade`) | C→S | `1157/11` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/11` | `homestead.speedUpgrade` (`homestead.Dn_SpeedUpgrade`) | S→C | `1157/11` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/12` | `homestead.recvUpgradeReward` (`uint32`) | C→S | `1157/12` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/12` | `homestead.recvUpgradeReward` (`homestead.Dn_RecvUpgradeReward`) | S→C | `1157/12` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/13` | `homestead.unlockUpgradeSlot` (`uint32`) | C→S | `1157/13` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/13` | `homestead.unlockUpgradeSlot` (`msg.Cost`) | S→C | `1157/13` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/14` | `homestead.heroAssignToRegion` (`homestead.Up_HeroAssignToRegion`) | C→S | `1157/14` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/14` | `homestead.heroAssignToRegion` (`homestead.Dn_HeroAssignToRegion`) | S→C | `1157/14` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/15` | `homestead.startRegionBattle` (`cs_common.Up_StartBattle`) | C→S | `1157/15` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/15` | `homestead.startRegionBattle` (`cs_common.Dn_StartBattle`) | S→C | `1157/15` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/16` | `homestead.endRegionBattle` (`cs_common.Up_EndBattle`) | C→S | `1157/16` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/16` | `homestead.endRegionBattle` (`homestead.Dn_EndRegionBattle`) | S→C | `1157/16` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/19` | `homestead.setTransportTowerName` (`homestead.Up_SetTransportTowerName`) | C→S | `1157/19` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/19` | `homestead.setTransportTowerName` (`msg.Empty`) | S→C | `1157/19` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/25` | `homestead.harvest` (`homestead.Up_Harvest`) | C→S | `1157/25` | homestead | DECODED | `cs/homestead/homestead.proto`; decoded: yes |
| `1157/25` | `homestead.harvest` (`homestead.Dn_Harvest`) | S→C | `1157/25` | homestead | DECODED | `cs/homestead/homestead.proto`; decoded: yes |
| `1157/26` | `homestead.heroAssign` (`homestead.Up_HeroAssign`) | C→S | `1157/26` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/26` | `homestead.heroAssign` (`homestead.Dn_HeroAssign`) | S→C | `1157/26` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/27` | `homestead.transfer` (`cs_common.Up_TransferGoods`) | C→S | `1157/27` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/27` | `homestead.transfer` (`homestead.Dn_Transfer`) | S→C | `1157/27` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/28` | `homestead.setMaterial` (`homestead.Up_SetMaterial`) | C→S | `1157/28` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/28` | `homestead.setMaterial` (`homestead.Dn_SetMaterial`) | S→C | `1157/28` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/29` | `homestead.unlockFormula` (`uint32`) | C→S | `1157/29` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/29` | `homestead.unlockFormula` (`msg.Cost`) | S→C | `1157/29` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/30` | `homestead.decorationCompose` (`cs_common.Up_DecorationComposeGoods`) | C→S | `1157/30` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/30` | `homestead.decorationCompose` (`homestead.Dn_DecorationCompose`) | S→C | `1157/30` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/31` | `homestead.review` (`homestead.Up_Review`) | C→S | `1157/31` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/31` | `homestead.review` (`msg.Empty`) | S→C | `1157/31` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/32` | `homestead.collectResource` (`homestead.Up_CollectResource`) | C→S | `1157/32` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/32` | `homestead.collectResource` (`homestead.Dn_CollectResource`) | S→C | `1157/32` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/33` | `homestead.refreshCollections` (`homestead.Up_RefreshCollections`) | C→S | `1157/33` | homestead | DECODED | `cs/homestead/homestead.proto`; decoded: yes |
| `1157/33` | `homestead.refreshCollections` (`msg.Empty`) | S→C | `1157/33` | homestead | DECODED | `cs/homestead/homestead.proto`; decoded: yes |
| `1157/34` | `homestead.setDecorationState` (`homestead.Up_SetDecorationState`) | C→S | `1157/34` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/34` | `homestead.setDecorationState` (`msg.Empty`) | S→C | `1157/34` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/35` | `homestead.decorationComposeOneKey` (`homestead.Up_DecorationComposeOneKey`) | C→S | `1157/35` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/35` | `homestead.decorationComposeOneKey` (`homestead.Dn_DecorationComposeOneKey`) | S→C | `1157/35` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/36` | `homestead.oneKeyHarvest` (`msg.Empty`) | C→S | `1157/36` | homestead | DECODED | `cs/homestead/homestead.proto`; decoded: yes |
| `1157/36` | `homestead.oneKeyHarvest` (`homestead.Dn_OneKeyHarvest`) | S→C | `1157/36` | homestead | DECODED | `cs/homestead/homestead.proto`; decoded: yes |
| `1157/37` | `homestead.refreshIdle` (`homestead.Up_RefreshIdle`) | C→S | `1157/37` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1157/37` | `homestead.refreshIdle` (`homestead.Dn_RefreshIdle`) | S→C | `1157/37` | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `1158/1` | `abyss.openPanel` (`msg.Empty`) | C→S | `1158/1` | abyss | SCHEMA | `cs/abyss/abyss.proto` |
| `1158/1` | `abyss.openPanel` (`abyss.Dn_OpenPanel`) | S→C | `1158/1` | abyss | SCHEMA | `cs/abyss/abyss.proto` |
| `1158/2` | `abyss.startBattle` (`cs_common.Up_StartBattle`) | C→S | `1158/2` | abyss | SCHEMA | `cs/abyss/abyss.proto` |
| `1158/2` | `abyss.startBattle` (`cs_common.Dn_StartBattle`) | S→C | `1158/2` | abyss | SCHEMA | `cs/abyss/abyss.proto` |
| `1158/3` | `abyss.endBattle` (`cs_common.Up_EndBattle`) | C→S | `1158/3` | abyss | SCHEMA | `cs/abyss/abyss.proto` |
| `1158/3` | `abyss.endBattle` (`abyss.Dn_EndBattle`) | S→C | `1158/3` | abyss | SCHEMA | `cs/abyss/abyss.proto` |
| `1158/4` | `abyss.queryLevel` (`abyss.Up_QueryLevel`) | C→S | `1158/4` | abyss | SCHEMA | `cs/abyss/abyss.proto` |
| `1158/4` | `abyss.queryLevel` (`abyss.Dn_QueryLevel`) | S→C | `1158/4` | abyss | SCHEMA | `cs/abyss/abyss.proto` |
| `1158/5` | `abyss.openFirstPassPanel` (`msg.Empty`) | C→S | `1158/5` | abyss | SCHEMA | `cs/abyss/abyss.proto` |
| `1158/5` | `abyss.openFirstPassPanel` (`abyss.Dn_OpenFirstPassPanel`) | S→C | `1158/5` | abyss | SCHEMA | `cs/abyss/abyss.proto` |
| `1158/6` | `abyss.recvFirstPassReward` (`uint32`) | C→S | `1158/6` | abyss | SCHEMA | `cs/abyss/abyss.proto` |
| `1158/6` | `abyss.recvFirstPassReward` (`msg.Reward`) | S→C | `1158/6` | abyss | SCHEMA | `cs/abyss/abyss.proto` |
| `1158/7` | `abyss.overwhelm` (`msg.Empty`) | C→S | `1158/7` | abyss | SCHEMA | `cs/abyss/abyss.proto` |
| `1158/7` | `abyss.overwhelm` (`abyss.Dn_Overwhelm`) | S→C | `1158/7` | abyss | SCHEMA | `cs/abyss/abyss.proto` |
| `1159/1` | `battle_pass.openPanel` (`uint32`) | C→S | `1159/1` | battle_pass | DECODED | `cs/battle_pass/battle_pass.proto`; decoded: yes |
| `1159/1` | `battle_pass.openPanel` (`msg.BattlePass`) | S→C | `1159/1` | battle_pass | DECODED | `cs/battle_pass/battle_pass.proto`; decoded: yes |
| `1159/2` | `battle_pass.recvOneReward` (`battle_pass.Up_RecvOneReward`) | C→S | `1159/2` | battle_pass | SCHEMA | `cs/battle_pass/battle_pass.proto` |
| `1159/2` | `battle_pass.recvOneReward` (`msg.Reward`) | S→C | `1159/2` | battle_pass | SCHEMA | `cs/battle_pass/battle_pass.proto` |
| `1159/3` | `battle_pass.recvAllReward` (`uint32`) | C→S | `1159/3` | battle_pass | DECODED | `cs/battle_pass/battle_pass.proto`; decoded: yes |
| `1159/3` | `battle_pass.recvAllReward` (`battle_pass.Dn_RecvAllReward`) | S→C | `1159/3` | battle_pass | DECODED | `cs/battle_pass/battle_pass.proto`; decoded: yes |
| `1159/4` | `battle_pass.buyLv` (`battle_pass.Up_BuyLv`) | C→S | `1159/4` | battle_pass | SCHEMA | `cs/battle_pass/battle_pass.proto` |
| `1159/4` | `battle_pass.buyLv` (`msg.CostReward`) | S→C | `1159/4` | battle_pass | SCHEMA | `cs/battle_pass/battle_pass.proto` |
| `1159/5` | `battle_pass.upgradeToUltimate` (`uint32`) | C→S | `1159/5` | battle_pass | SCHEMA | `cs/battle_pass/battle_pass.proto` |
| `1159/5` | `battle_pass.upgradeToUltimate` (`msg.CostReward`) | S→C | `1159/5` | battle_pass | SCHEMA | `cs/battle_pass/battle_pass.proto` |
| `1160/1` | `mini_story.openPanel` (`mini_story.Up_OpenPanel`) | C→S | `1160/1` | mini_story | DECODED | `cs/mini_story/mini_story.proto`; decoded: yes |
| `1160/1` | `mini_story.openPanel` (`mini_story.Dn_OpenPanel`) | S→C | `1160/1` | mini_story | DECODED | `cs/mini_story/mini_story.proto`; decoded: yes |
| `1160/2` | `mini_story.startBattle` (`mini_story.Up_StartBattle`) | C→S | `1160/2` | mini_story | SCHEMA | `cs/mini_story/mini_story.proto` |
| `1160/2` | `mini_story.startBattle` (`cs_common.Dn_StartBattle`) | S→C | `1160/2` | mini_story | SCHEMA | `cs/mini_story/mini_story.proto` |
| `1160/3` | `mini_story.endBattle` (`mini_story.Up_EndBattle`) | C→S | `1160/3` | mini_story | SCHEMA | `cs/mini_story/mini_story.proto` |
| `1160/3` | `mini_story.endBattle` (`mini_story.Dn_EndBattle`) | S→C | `1160/3` | mini_story | SCHEMA | `cs/mini_story/mini_story.proto` |
| `1160/4` | `mini_story.finishNode` (`mini_story.StoryKey`) | C→S | `1160/4` | mini_story | SCHEMA | `cs/mini_story/mini_story.proto` |
| `1160/4` | `mini_story.finishNode` (`mini_story.Dn_FinishNode`) | S→C | `1160/4` | mini_story | SCHEMA | `cs/mini_story/mini_story.proto` |
| `1161/1` | `holmes_gacha.openPanel` (`msg.Empty`) | C→S | `1161/1` | holmes_gacha | DECODED | `cs/holmes_gacha/holmes_gacha.proto` (hot update 1463096 only); decoded: yes |
| `1161/1` | `holmes_gacha.openPanel` (`holmes_gacha.Dn_OpenPanel`) | S→C | `1161/1` | holmes_gacha | DECODED | `cs/holmes_gacha/holmes_gacha.proto` (hot update 1463096 only); decoded: yes |
| `1161/2` | `holmes_gacha.draw` (`holmes_gacha.Up_Draw`) | C→S | `1161/2` | holmes_gacha | SCHEMA | `cs/holmes_gacha/holmes_gacha.proto` (hot update 1463096 only) |
| `1161/2` | `holmes_gacha.draw` (`holmes_gacha.Dn_Draw`) | S→C | `1161/2` | holmes_gacha | SCHEMA | `cs/holmes_gacha/holmes_gacha.proto` (hot update 1463096 only) |
| `1162/1` | `grid_arena.openPanel` (`msg.Empty`) | C→S | `1162/1` | grid_arena | DECODED | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only); decoded: yes |
| `1162/1` | `grid_arena.openPanel` (`grid_arena.Dn_OpenPanel`) | S→C | `1162/1` | grid_arena | DECODED | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only); decoded: yes |
| `1162/2` | `grid_arena.startTour` (`msg.Empty`) | C→S | `1162/2` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/2` | `grid_arena.startTour` (`grid_arena.Dn_StartTour`) | S→C | `1162/2` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/3` | `grid_arena.endTour` (`msg.Empty`) | C→S | `1162/3` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/3` | `grid_arena.endTour` (`grid_arena.Dn_TourSettle`) | S→C | `1162/3` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/4` | `grid_arena.chooseSupply` (`enumx.GridArenaSupplyCategory`) | C→S | `1162/4` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/4` | `grid_arena.chooseSupply` (`msg.GridArenaSupply`) | S→C | `1162/4` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/5` | `grid_arena.pickSupply` (`uint32`) | C→S | `1162/5` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/5` | `grid_arena.pickSupply` (`msg.GridArenaSupply`) | S→C | `1162/5` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/6` | `grid_arena.recruit` (`uint32`) | C→S | `1162/6` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/6` | `grid_arena.recruit` (`grid_arena.Dn_Recruit`) | S→C | `1162/6` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/7` | `grid_arena.placePiece` (`msg.GridArenaPiece`) | C→S | `1162/7` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/7` | `grid_arena.placePiece` (`msg.GridArenaBoard`) | S→C | `1162/7` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/8` | `grid_arena.recallPiece` (`msg.GridArenaPiece`) | C→S | `1162/8` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/8` | `grid_arena.recallPiece` (`msg.GridArenaBoard`) | S→C | `1162/8` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/9` | `grid_arena.match` (`msg.Empty`) | C→S | `1162/9` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/9` | `grid_arena.match` (`msg.GridArenaOpponent`) | S→C | `1162/9` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/10` | `grid_arena.battle` (`cs_common.Up_AutoBattle`) | C→S | `1162/10` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/10` | `grid_arena.battle` (`grid_arena.Dn_Battle`) | S→C | `1162/10` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/11` | `grid_arena.queryRecords` (`msg.Empty`) | C→S | `1162/11` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/11` | `grid_arena.queryRecords` (`grid_arena.Dn_QueryRecords`) | S→C | `1162/11` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/12` | `grid_arena.queryRecordDetail` (`uint32`) | C→S | `1162/12` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/12` | `grid_arena.queryRecordDetail` (`grid_arena.Dn_QueryRecordDetail`) | S→C | `1162/12` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/13` | `grid_arena.recallAll` (`msg.Empty`) | C→S | `1162/13` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/13` | `grid_arena.recallAll` (`msg.GridArenaBoard`) | S→C | `1162/13` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/14` | `grid_arena.buyChallenge` (`msg.Empty`) | C→S | `1162/14` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1162/14` | `grid_arena.buyChallenge` (`grid_arena.Dn_BuyChallenge`) | S→C | `1162/14` | grid_arena | SCHEMA | `cs/grid_arena/grid_arena.proto` (hot update 1463096 only) |
| `1163/1` | `card_trade.openPanel` (`msg.Empty`) | C→S | `1163/1` | card_trade | DECODED | `cs/card_trade/card_trade.proto` (hot update 1479368 only); decoded: yes |
| `1163/1` | `card_trade.openPanel` (`card_trade.Dn_OpenPanel`) | S→C | `1163/1` | card_trade | DECODED | `cs/card_trade/card_trade.proto` (hot update 1479368 only); decoded: yes |
| `push/11` | `push.newFriendID` (`int64`) | push | none | push | SCHEMA | `cs/push/push.proto` |
| `push/12` | `push.rmFriend` (`int64`) | push | none | push | SCHEMA | `cs/push/push.proto` |
| `push/13` | `push.newMysticalCode` (`bool`) | push | none | push | SCHEMA | `cs/push/push.proto` |
| `push/14` | `push.guild` (`guild.Push`) | push | none | guild | DECODED | `cs/push/push.proto`; decoded: yes |
| `push/14/1` | `guild.guildInfo` (`guild.PushGuild`) | push | none | guild | SCHEMA | `cs/guild/guild.proto` |
| `push/14/2` | `guild.uGuildInfo` (`guild.PushUGuild`) | push | none | guild | DECODED | `cs/guild/guild.proto`; decoded: yes |
| `push/14/3` | `guild.crowd` (`guild.PushCrowd`) | push | none | guild | DECODED | `cs/guild/guild.proto`; decoded: yes |
| `push/14/4` | `guild.guildLv` (`uint32`) | push | none | guild | SCHEMA | `cs/guild/guild.proto` |
| `push/14/5` | `guild.mergeResult` (`guild.PushMergeResult`) | push | none | guild | SCHEMA | `cs/guild/guild.proto` |
| `push/15` | `push.chargeMaintenance` (`cs_common.Dn_ChargeMaintenance`) | push | none | cs_common | SCHEMA | `cs/push/push.proto` |
| `push/16` | `push.boost` (`boost.Push`) | push | none | boost | SCHEMA | `cs/push/push.proto` |
| `push/16/1` | `boost.newBoostRequest` (`msg.BoostOther`) | push | none | boost | SCHEMA | `cs/boost/boost.proto` |
| `push/16/2` | `boost.rmBoostRequest` (`msg.BoostOther`) | push | none | boost | SCHEMA | `cs/boost/boost.proto` |
| `push/16/3` | `boost.boostSelf` (`msg.BoostSelf`) | push | none | boost | SCHEMA | `cs/boost/boost.proto` |
| `push/16/4` | `boost.rmBoostSelf` (`msg.BoostKey`) | push | none | boost | SCHEMA | `cs/boost/boost.proto` |
| `push/17` | `push.mercenary` (`mercenary.Push`) | push | none | mercenary | SCHEMA | `cs/push/push.proto` |
| `push/17/1` | `mercenary.newMercenaryRequest` (`msg.MercenaryOther`) | push | none | mercenary | SCHEMA | `cs/mercenary/mercenary.proto` |
| `push/17/2` | `mercenary.rmMercenaryRequest` (`msg.MercenaryOther`) | push | none | mercenary | SCHEMA | `cs/mercenary/mercenary.proto` |
| `push/17/3` | `mercenary.mercenarySelf` (`msg.MercenarySelf`) | push | none | mercenary | SCHEMA | `cs/mercenary/mercenary.proto` |
| `push/17/4` | `mercenary.rmMercenarySelf` (`msg.MercenaryKey`) | push | none | mercenary | SCHEMA | `cs/mercenary/mercenary.proto` |
| `push/18` | `push.backdoorTs` (`int64`) | push | none | push | SCHEMA | `cs/push/push.proto` |
| `push/19` | `push.teamBattle` (`team_battle.Push`) | push | none | team_battle | SCHEMA | `cs/push/push.proto` |
| `push/19/1` | `team_battle.enterRoom` (`team_battle.Dn_EnterRoom`) | push | none | team_battle | SCHEMA | `cs/team_battle/team_battle.proto` |
| `push/19/2` | `team_battle.ready` (`team_battle.Dn_Ready`) | push | none | team_battle | SCHEMA | `cs/team_battle/team_battle.proto` |
| `push/19/3` | `team_battle.setFairy` (`team_battle.Dn_SetFairy`) | push | none | team_battle | SCHEMA | `cs/team_battle/team_battle.proto` |
| `push/19/4` | `team_battle.setSlot` (`msg.SlotUnit`) | push | none | team_battle | SCHEMA | `cs/team_battle/team_battle.proto` |
| `push/19/5` | `team_battle.challenge` (`team_battle.Dn_Challenge`) | push | none | team_battle | SCHEMA | `cs/team_battle/team_battle.proto` |
| `push/20` | `push.hunt` (`hunt.Push`) | push | none | hunt | SCHEMA | `cs/push/push.proto` |
| `push/20/1` | `hunt.huntReward` (`msg.HuntRewardInfo`) | push | none | hunt | SCHEMA | `cs/hunt/hunt.proto` |
| `push/21` | `push.graid` (`graid.Push`) | push | none | graid | SCHEMA | `cs/push/push.proto` |
| `push/22` | `push.needReportYiDunToken` (`bool`) | push | none | push | SCHEMA | `cs/push/push.proto` |
| `push/23` | `push.megaBoss` (`mega_boss.Push`) | push | none | mega_boss | DECODED | `cs/push/push.proto`; decoded: yes |
| `push/23/1` | `mega_boss.login` (`cs_common.Dn_MegaBoss`) | push | none | mega_boss | DECODED | `cs/mega_boss/mega_boss.proto`; decoded: yes |
| `push/23/2` | `mega_boss.state` (`mega_boss.StateInfo`) | push | none | mega_boss | SCHEMA | `cs/mega_boss/mega_boss.proto` |
| `push/24` | `push.wzArena` (`wz_arena.Push`) | push | none | wz_arena | DECODED | `cs/push/push.proto`; decoded: yes |
| `push/24/1` | `wz_arena.calc` (`wz_arena.Push_DailyCalc`) | push | none | wz_arena | DECODED | `cs/wz_arena/wz_arena.proto`; decoded: yes |
| `push/24/2` | `wz_arena.newRank` (`int64`) | push | none | wz_arena | SCHEMA | `cs/wz_arena/wz_arena.proto` |
| `push/25` | `push.galaxyFestival` (`galaxy_festival.Push`) | push | none | galaxy_festival | SCHEMA | `cs/push/push.proto` |
| `push/25/1` | `galaxy_festival.knowledgeContestStat` (`galaxy_festival.Dn_KnowledgeContestStat`) | push | none | galaxy_festival | SCHEMA | `cs/galaxy_festival/galaxy_festival.proto` |
| `push/26` | `push.guildBoss` (`guild_boss.Push`) | push | none | guild_boss | SCHEMA | `cs/push/push.proto` |
| `push/26/1` | `guild_boss.change` (`guild_boss.Push_BossChange`) | push | none | guild_boss | SCHEMA | `cs/guild_boss/guild_boss.proto` |
| `push/27` | `push.mine` (`mine.Push`) | push | none | mine | SCHEMA | `cs/push/push.proto` |
| `push/27/1` | `mine.atking` (`mine.PushAtking`) | push | none | mine | SCHEMA | `cs/mine/mine.proto` |
| `push/27/2` | `mine.defing` (`mine.PushDefing`) | push | none | mine | SCHEMA | `cs/mine/mine.proto` |
| `push/28` | `push.danceParty` (`dance_party.Push`) | push | none | dance_party | SCHEMA | `cs/push/push.proto` |
| `push/28/1` | `dance_party.plane` (`dance_party.PushPlane`) | push | none | dance_party | SCHEMA | `cs/dance_party/dance_party.proto` |
| `push/29` | `push.stage` (`stage.Push`) | push | none | stage | SCHEMA | `cs/push/push.proto` |
| `push/30` | `push.newRewardHub` (`cs_common.Dn_RewardHubEntry`) | push | none | cs_common | SCHEMA | `cs/push/push.proto` |
| `push/31` | `push.tycoon` (`tycoon.Push`) | push | none | tycoon | SCHEMA | `cs/push/push.proto` |
| `push/32` | `push.guildWar` (`guild_war.Push`) | push | none | guild_war | SCHEMA | `cs/push/push.proto` |
| `push/33` | `push.vacuityBoss` (`vacuity_boss.Push`) | push | none | vacuity_boss | SCHEMA | `cs/push/push.proto` |
| `push/33/2` | `vacuity_boss.vacuityBossEvent` (`vacuity_boss.VacuityBossEvent`) | push | none | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `push/33/3` | `vacuity_boss.joinedUIDs` (`vacuity_boss.JoinedUIDs`) | push | none | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `push/33/4` | `vacuity_boss.doAction` (`vacuity_boss.DoAction`) | push | none | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `push/33/5` | `vacuity_boss.finalData` (`vacuity_boss.FinalData`) | push | none | vacuity_boss | SCHEMA | `cs/vacuity_boss/vacuity_boss.proto` |
| `push/34` | `push.puzzle_match` (`puzzle_match.Push`) | push | none | puzzle_match | SCHEMA | `cs/push/push.proto` |
| `push/34/1` | `puzzle_match.team` (`puzzle_match.Dn_Team`) | push | none | puzzle_match | SCHEMA | `cs/puzzle_match/puzzle_match.proto` |
| `push/34/2` | `puzzle_match.leave` (`puzzle_match.Dn_Leave`) | push | none | puzzle_match | SCHEMA | `cs/puzzle_match/puzzle_match.proto` |
| `push/35` | `push.homestead` (`homestead.Push`) | push | none | homestead | SCHEMA | `cs/push/push.proto` |
| `push/35/10` | `homestead.homestead` (`cs_common.Dn_PushHomestead`) | push | none | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `push/35/11` | `homestead.homesteadMapReview` (`cs_common.Dn_PushHomesteadMapReview`) | push | none | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `push/35/12` | `homestead.hsRefreshCollections` (`cs_common.Dn_PushHSRefreshCollections`) | push | none | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `push/35/13` | `homestead.hsAssist` (`cs_common.Dn_PushHomesteadSpeedUpAssist`) | push | none | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `push/35/14` | `homestead.hsDarkInvasion` (`cs_common.Dn_PushHSDarkInvasion`) | push | none | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `push/35/15` | `homestead.hsExpandRegion` (`homestead.Dn_PushExpandRegion`) | push | none | homestead | SCHEMA | `cs/homestead/homestead.proto` |
| `push/36` | `push.homesteadSocial` (`homestead_social.HSVisitPush`) | push | none | homestead_social | SCHEMA | `cs/push/push.proto` |
| `push/36/10` | `homestead_social.mapChanged` (`msg.Empty`) | push | none | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `push/36/11` | `homestead_social.homestead` (`cs_common.Dn_PushHomestead`) | push | none | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `push/36/12` | `homestead_social.visitPass` (`msg.HSVisit`) | push | none | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `push/36/13` | `homestead_social.midAutumn` (`cs_common.Dn_PushHSMidAutumn`) | push | none | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `push/36/14` | `homestead_social.springFish` (`cs_common.Dn_PushHSSpringFish`) | push | none | homestead_social | SCHEMA | `cs/homestead_social/homestead_social.proto` |
| `push/37` | `push.voidRent` (`void_rent.Push`) | push | none | void_rent | SCHEMA | `cs/push/push.proto` |
| `push/38` | `push.homesteadDeco` (`homestead.PushDeco`) | push | none | homestead | DECODED | `cs/push/push.proto`; decoded: yes |
| `push/39` | `push.team` (`team.Push`) | push | none | team | SCHEMA | `cs/push/push.proto` |
| `push/39/1` | `team.team` (`cs_common.Dn_TeamInfo`) | push | none | team | SCHEMA | `cs/team/team.proto` |
| `push/39/2` | `team.leaveInfo` (`team.Dn_LeavePush`) | push | none | team | SCHEMA | `cs/team/team.proto` |
| `push/40` | `push.progressionBar` (`progression_bar.Push`) | push | none | progression_bar | SCHEMA | `cs/push/push.proto` |
| `push/41` | `push.crisisIncident` (`crisis_incident.Push`) | push | none | crisis_incident | SCHEMA | `cs/push/push.proto` |
| `push/41/10` | `crisis_incident.login` (`crisis_incident.PushLogin`) | push | none | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `push/41/11` | `crisis_incident.ciChange` (`crisis_incident.PushCIChange`) | push | none | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `push/41/12` | `crisis_incident.rangeChange` (`cs_common.Dn_CrisisIncidentRange`) | push | none | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `push/41/13` | `crisis_incident.scoreChange` (`crisis_incident.PushScoreChange`) | push | none | crisis_incident | SCHEMA | `cs/crisis_incident/crisis_incident.proto` |
| `push/42` | `push.harvestGod` (`harvest_god.Push`) | push | none | harvest_god | DECODED | `cs/push/push.proto`; decoded: yes |
| `push/42/1` | `harvest_god.info` (`cs_common.Dn_HarvestGod`) | push | none | harvest_god | DECODED | `cs/harvest_god/harvest_god.proto`; decoded: yes |
| `push/42/2` | `harvest_god.state` (`harvest_god.StateInfo`) | push | none | harvest_god | SCHEMA | `cs/harvest_god/harvest_god.proto` |
| `push/42/3` | `harvest_god.topRank` (`harvest_god.TopRank`) | push | none | harvest_god | SCHEMA | `cs/harvest_god/harvest_god.proto` |
| `push/43` | `push.homesteadDarkInvasion` (`homestead_dark_invasion.Push`) | push | none | homestead_dark_invasion | DECODED | `cs/push/push.proto`; decoded: yes |
| `push/43/1` | `homestead_dark_invasion.addWaitHelpUid` (`int64`) | push | none | homestead_dark_invasion | DECODED | `cs/homestead_dark_invasion/homestead_dark_invasion.proto`; decoded: yes |
| `push/43/2` | `homestead_dark_invasion.rmWaitHelpUid` (`int64`) | push | none | homestead_dark_invasion | DECODED | `cs/homestead_dark_invasion/homestead_dark_invasion.proto`; decoded: yes |
| `push/45` | `push.guildOrder` (`guild_order.Push`) | push | none | guild_order | SCHEMA | `cs/push/push.proto` |
| `push/46` | `push.guildVault` (`guild_vault.Push`) | push | none | guild_vault | SCHEMA | `cs/push/push.proto` |
| `push/46/10` | `guild_vault.uncover` (`guild_vault.PushUncover`) | push | none | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `push/46/11` | `guild_vault.eventChange` (`guild_vault.PushMapEventChange`) | push | none | guild_vault | SCHEMA | `cs/guild_vault/guild_vault.proto` |
| `push/47` | `push.homesteadEnvelope` (`homestead_envelope.Push`) | push | none | homestead_envelope | SCHEMA | `cs/push/push.proto` |
| `push/47/10` | `homestead_envelope.envelopes` (`homestead_envelope.Dn_HSEnvelope`) | push | none | homestead_envelope | SCHEMA | `cs/homestead_envelope/homestead_envelope.proto` |
| `push/47/11` | `homestead_envelope.envelopeOpen` (`homestead_envelope.Dn_PushHSEnvelopeOpen`) | push | none | homestead_envelope | SCHEMA | `cs/homestead_envelope/homestead_envelope.proto` |
| `push/48` | `push.draft` (`draft.Push`) | push | none | draft | SCHEMA | `cs/push/push.proto` |
| `push/48/1` | `draft.start` (`draft.PushStart`) | push | none | draft | SCHEMA | `cs/draft/draft.proto` |
| `push/48/2` | `draft.periodChange` (`draft.PushPeriodChange`) | push | none | draft | SCHEMA | `cs/draft/draft.proto` |
| `push/48/3` | `draft.battleResult` (`draft.PushBattleResult`) | push | none | draft | SCHEMA | `cs/draft/draft.proto` |
| `push/48/4` | `draft.playerEmoji` (`draft.PushPlayerEmoji`) | push | none | draft | SCHEMA | `cs/draft/draft.proto` |
| `push/48/5` | `draft.matchmakingOvertime` (`draft.PushMatchmakingOvertime`) | push | none | draft | SCHEMA | `cs/draft/draft.proto` |
| `push/48/10` | `draft.watch` (`draft.PushWatch`) | push | none | draft | SCHEMA | `cs/draft/draft.proto` |
| `push/48/11` | `draft.bet` (`draft.PushBet`) | push | none | draft | SCHEMA | `cs/draft/draft.proto` |
| `push/48/12` | `draft.watcherEmoji` (`draft.PushWatcherEmoji`) | push | none | draft | SCHEMA | `cs/draft/draft.proto` |
| `push/48/13` | `draft.betResult` (`draft.PushBetResult`) | push | none | draft | SCHEMA | `cs/draft/draft.proto` |
| `push/48/14` | `draft.memberExit` (`draft.PushMemberExit`) | push | none | draft | SCHEMA | `cs/draft/draft.proto` |
| `push/48/15` | `draft.forceClose` (`draft.PushForceClose`) | push | none | draft | SCHEMA | `cs/draft/draft.proto` |
| `push/48/16` | `draft.banHero` (`draft.PushBanHero`) | push | none | draft | SCHEMA | `cs/draft/draft.proto` |
| `push/49` | `push.cardGame` (`card_game.Dn_CardGame`) | push | none | card_game | SCHEMA | `cs/push/push.proto` |
| `push/50` | `push.championship` (`championship.Push`) | push | none | championship | SCHEMA | `cs/push/push.proto` |
| `push/50/1` | `championship.championshipPlayerRankReward` (`msg.ChampionshipPlayerRankReward`) | push | none | championship | SCHEMA | `cs/championship/championship.proto` |
| `push/50/2` | `championship.curPlayerEntry` (`msg.ChampionshipPlayerEntry`) | push | none | championship | SCHEMA | `cs/championship/championship.proto` |
| `push/51` | `push.guildVs` (`guild_vs.Push`) | push | none | guild_vs | SCHEMA | `cs/push/push.proto` |
| `push/51/1` | `guild_vs.bossDamageChange` (`guild_vs.PushBossDamageChange`) | push | none | guild_vs | SCHEMA | `cs/guild_vs/guild_vs.proto` |
| `push/52` | `push.academyWorld` (`academy_world.Push`) | push | none | academy_world | SCHEMA | `cs/push/push.proto` |
| `push/52/1` | `academy_world.guilds` (`academy_world.PushGuilds`) | push | none | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `push/52/2` | `academy_world.regions` (`academy_world.PushRegions`) | push | none | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `push/52/3` | `academy_world.warGids` (`academy_world.PushWarGids`) | push | none | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `push/52/4` | `academy_world.squads` (`academy_world.PushSquads`) | push | none | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `push/52/5` | `academy_world.abandonPriority` (`academy_world.PushAbandonPriority`) | push | none | academy_world | SCHEMA | `cs/academy_world/academy_world.proto` |
| `push/53` | `push.slgMap` (`slg_map.Push`) | push | none | slg_map | SCHEMA | `cs/push/push.proto` |
| `push/53/1` | `slg_map.reEnter` (`msg.Empty`) | push | none | slg_map | SCHEMA | `cs/slg_map/slg_map.proto` |
| `push/54` | `push.guildHuntRally` (`guild_hunt_rally.Push`) | push | none | guild_hunt_rally | DECODED | `cs/push/push.proto`; decoded: yes |
| `push/54/1` | `guild_hunt_rally.rally` (`guild_hunt_rally.Dn_RallyTeam`) | push | none | guild_hunt_rally | DECODED | `cs/guild_hunt_rally/guild_hunt_rally.proto`; decoded: yes |
| `push/54/2` | `guild_hunt_rally.settle` (`guild_hunt_rally.Push_RallySettle`) | push | none | guild_hunt_rally | DECODED | `cs/guild_hunt_rally/guild_hunt_rally.proto`; decoded: yes |
| `push/54/3` | `guild_hunt_rally.newRally` (`msg.Empty`) | push | none | guild_hunt_rally | SCHEMA | `cs/guild_hunt_rally/guild_hunt_rally.proto` |
| `push/54/4` | `guild_hunt_rally.noRally` (`msg.Empty`) | push | none | guild_hunt_rally | DECODED | `cs/guild_hunt_rally/guild_hunt_rally.proto`; decoded: yes |
| `push/55` | `push.bvb` (`bvb.Push`) | push | none | bvb | SCHEMA | `cs/push/push.proto` |
| `push/55/10` | `bvb.enterRoom` (`bvb.PushEnterRoom`) | push | none | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `push/55/11` | `bvb.periodChange` (`bvb.PushPeriodChange`) | push | none | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `push/55/12` | `bvb.betRate` (`bvb.BVBBetRate`) | push | none | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `push/55/13` | `bvb.roundSettle` (`bvb.PushRoundSettle`) | push | none | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `push/55/14` | `bvb.memberChange` (`bvb.PushMemberChange`) | push | none | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `push/55/15` | `bvb.gameOver` (`bvb.PushGameOver`) | push | none | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `push/55/16` | `bvb.envelopeTip` (`bvb.PushEnvelopeTip`) | push | none | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `push/55/17` | `bvb.searchChange` (`bvb.PushSearchChange`) | push | none | bvb | SCHEMA | `cs/bvb/bvb.proto` |
| `push/56` | `push.guildCoopBoss` (`guild_coop_boss.Push`) | push | none | guild_coop_boss | SCHEMA | `cs/push/push.proto` |
| `push/56/1` | `guild_coop_boss.memberDamage` (`guild_coop_boss.PushMemberDamage`) | push | none | guild_coop_boss | SCHEMA | `cs/guild_coop_boss/guild_coop_boss.proto` |

## World-map channel (aoi)

The world-map connection has its own envelope (`aoi/aoi.proto`), not `cs.Up`/`cs.Dn`, so its messages are named
here by the oneof field in that envelope: `aoi/n` a request (`aoi.Up_Union`), `aoi-dn/n` its reply
(`aoi.Dn_Union`, paired by action name; numbers differ), `aoi-notify/n` an update the client sends with no reply
(`aoi.Notify_Union`), `aoi-push/n` a server push (`aoi.Push_Union`). Frames: flag `0x00` request, `0x02` notify,
`0x04` reply, `0x06` push, clear text, unsigned. MEASURED (PROTO-5 capture, Android: 194 of 194 up, 52 of 52 down
decode with these types); details in [transport.md](transport.md). Rows written from the hot-update schemas
(LD-12; the shipped `aoi.proto` is the same for these messages, ASSUMED). IMPLEMENTED: `gamelab/server/aoi.py`
(SRV-7). 25 rows: 6 requests, 6 replies, 5 notifies, 8 pushes.

| ID | Name | Dir | Pair | Feature | Status | Evidence |
|---|---|---|---|---|---|---|
| `aoi/10` | `aoi.login` (`aoi.Up_Login`) | C→S | `aoi-dn/3` | aoi | IMPLEMENTED | `aoi/aoi.proto`; capture (PROTO-5) and SRV-7 run; decoded: yes |
| `aoi-dn/3` | `aoi.login` (`aoi.Dn_Login`) | S→C | `aoi/10` | aoi | IMPLEMENTED | `aoi/aoi.proto`; capture (PROTO-5) and SRV-7 run; decoded: yes |
| `aoi/11` | `aoi.heartbeat` (`aoi.Up_Heartbeat`) | C→S | `aoi-dn/4` | aoi | IMPLEMENTED | `aoi/aoi.proto`; capture (PROTO-5) and SRV-7 run; decoded: yes |
| `aoi-dn/4` | `aoi.heartbeat` (`aoi.Dn_Heartbeat`) | S→C | `aoi/11` | aoi | IMPLEMENTED | `aoi/aoi.proto`; capture (PROTO-5) and SRV-7 run; decoded: yes |
| `aoi/12` | `aoi.changeMap` (`aoi.Up_ChangeMap`) | C→S | `aoi-dn/5` | aoi | IMPLEMENTED | `aoi/aoi.proto`; capture (PROTO-5) and SRV-7 run; decoded: yes |
| `aoi-dn/5` | `aoi.changeMap` (`msg.Empty`) | S→C | `aoi/12` | aoi | IMPLEMENTED | `aoi/aoi.proto`; capture (PROTO-5) and SRV-7 run; decoded: yes |
| `aoi/13` | `aoi.queryInactiveMap` (`uint32`) | C→S | `aoi-dn/6` | aoi | SCHEMA | `aoi/aoi.proto` |
| `aoi-dn/6` | `aoi.queryInactiveMap` (`aoi.Dn_QueryInactiveMap`) | S→C | `aoi/13` | aoi | SCHEMA | `aoi/aoi.proto` |
| `aoi/14` | `aoi.queryMatesMap` (`uint32`) | C→S | `aoi-dn/7` | aoi | SCHEMA | `aoi/aoi.proto` |
| `aoi-dn/7` | `aoi.queryMatesMap` (`aoi.Dn_QueryMates`) | S→C | `aoi/14` | aoi | SCHEMA | `aoi/aoi.proto` |
| `aoi/15` | `aoi.queryGuildCrowdStates` (`msg.Empty`) | C→S | `aoi-dn/8` | aoi | DECODED | `aoi/aoi.proto`; decoded: yes |
| `aoi-dn/8` | `aoi.queryGuildCrowdStates` (`aoi.Dn_GuildCrowdStates`) | S→C | `aoi/15` | aoi | DECODED | `aoi/aoi.proto`; decoded: yes |
| `aoi-notify/10` | `aoi.action` (`aoi.Up_Action`) | C→S | none | aoi | DECODED | `aoi/aoi.proto`; capture (PROTO-5); decoded: yes |
| `aoi-notify/11` | `aoi.viewGrid` (`uint32`) | C→S | none | aoi | DECODED | `aoi/aoi.proto`; capture (PROTO-5); decoded: yes |
| `aoi-notify/12` | `aoi.behaviour` (`aoi.Up_Behaviour`) | C→S | none | aoi | SCHEMA | `aoi/aoi.proto` |
| `aoi-notify/13` | `aoi.stateToGuild` (`aoi.CrowdState`) | C→S | none | aoi | DECODED | `aoi/aoi.proto`; capture (PROTO-5); decoded: yes |
| `aoi-notify/14` | `aoi.addMapBuff` (`aoi.MapBuff`) | C→S | none | aoi | DECODED | `aoi/aoi.proto`; decoded: yes |
| `aoi-push/3` | `aoi.actions` (`aoi.Push_Actions`) | push | none | aoi | DECODED | `aoi/aoi.proto`; capture (PROTO-5); decoded: yes |
| `aoi-push/4` | `aoi.kickout` (`aoi.Push_KickOut`) | push | none | aoi | SCHEMA | `aoi/aoi.proto` |
| `aoi-push/5` | `aoi.closeInstance` (`aoi.Push_CloseInstance`) | push | none | aoi | SCHEMA | `aoi/aoi.proto` |
| `aoi-push/6` | `aoi.guildCrowdState` (`aoi.Push_CrowdStatus`) | push | none | aoi | SCHEMA | `aoi/aoi.proto` |
| `aoi-push/7` | `aoi.danmaku` (`aoi.Push_Danmaku`) | push | none | aoi | SCHEMA | `aoi/aoi.proto` |
| `aoi-push/8` | `aoi.mapBuffs` (`aoi.Push_MapBuff`) | push | none | aoi | SCHEMA | `aoi/aoi.proto` |
| `aoi-push/9` | `aoi.whisper` (`aoi.Push_Whisper`) | push | none | aoi | SCHEMA | `aoi/aoi.proto` |
| `aoi-push/10` | `aoi.slgMap` (`aoi.Push_SlgMap`) | push | none | aoi | SCHEMA | `aoi/aoi.proto` |

## Messages in detail

Add a section for each message that the server implements or the simulator reads. Write the fields in our own
words, without pasting the schema.

### `11/1` `conn.Up_SDKLogin` (C→S), the first message after connecting

Signed (transport.md). READ IN CODE (schema) for numbers and types; meanings ASSUMED from the names.

| # | Field | Type | Meaning | Evidence |
|---|---|---|---|---|
| 1 | `appID` | int64 | the game's id with the account platform | READ IN CODE (schema) |
| 2 | `appUID` | string | the player's account id on that platform | READ IN CODE (schema) |
| 3 | `pToken` | string | the platform's login token, which the server exchanges for a session token | READ IN CODE (schema) |
| 4 | `isDebug` | bool | debug client flag | READ IN CODE (schema) |
| 5 | `svrLang` | enum `enumx.SvrLang` | server language | READ IN CODE (schema) |

### `11/1` `conn.Dn_SDKLogin` (S→C)

| # | Field | Type | Meaning | Evidence |
|---|---|---|---|---|
| 1 | `svrID` | uint32 | the game server the account is placed on; sent back in `Up_Login` | READ IN CODE (schema) |
| 2 | `iToken` | string | the session token; sent back in `Up_Login`, and from then on the token the client signs requests with | READ IN CODE (schema; `SetSdkLoginData` stores it as the login token, game_base 279706-279709, which `GetToken` returns, 279737-279743, for `GetMsgSign`) |
| 3 | `isNewAccount` | bool | first login of this account | READ IN CODE (schema) |

Server reply needed: ASSUMED `svrID` and a non-empty `iToken` (the client stores the reply and calls `Up_Login`
with both). The offline server sends `svrID = 1`, `iToken = "offline"` (SRV-1).

### `11/12` `conn.Up_Login` (C→S)

Signed. Fields 1-4 repeat the account and the session from `Dn_SDKLogin`; the rest describe the client: language,
time zone, push id, device info (`msg.DeviceInfo`), client version, address, host choice, chat language, and a
platform-specific block. READ IN CODE (schema). The reply `Dn_Login` carries the whole account (`cs_common.Dn_User`)
and `startCliSeq`, the first request number to use; its full field list is in `WORK/protos/cs_conn_conn.proto`.

### `11/12` `conn.Dn_Login` (S→C): the event schedules

The login lists the events of the account in two fields of `Dn_Login.user` (`cs_common.Dn_User`), and `Dn_Login` itself
holds the time the server opened. Both lists are keyed by config tables of the script pack, `Schedule` (what an event is
and how long it lasts) and `ScheduleOpen` (when it opens). `tools.almanac check` compares the tables with every login.

| # | Field | Type | Meaning | Evidence |
|---|---|---|---|---|
| 32 | `user.schedules` | repeated `msg.ScheduleEntry` | the events open at the login | READ IN CODE (schema); the meaning MEASURED (3,116 of 3,116 entries over all logins were open at theirs) |
| 1 | `ScheduleEntry.id` | uint32 | the row of `Schedule` | MEASURED (141 of 141 entries have the row) |
| 2 | `ScheduleEntry.openTs` | int64 | when it opened, epoch seconds: the opening rule below | MEASURED (124 of 141 follow from the tables; 15 opened by a condition of the user, which has no stated time; 2 are named by no row of `ScheduleOpen`) |
| 3 | `ScheduleEntry.closeTs` | int64 | `openTs` + `Schedule.EndDays` days; 0, no end, when the row is `IsEndless` | MEASURED (141 of 141) |
| 4 to 6 | `ScheduleEntry.spanID`, `modifiedActiveTs`, `modifiedDebriefTs` | uint32, int64, int64 | meaning not known; the last two were 0 in every entry | READ IN CODE (schema); the zeros MEASURED |
| 87 | `user.scheduleOpenIDs` | repeated uint32 | rows of `ScheduleOpen` that have opened, closed since or not, so it does not say what is open now, nor when a row opened. A row does not always stay listed: 3 rows of the type by revival are listed and later are not. For old rows it is no record of what the account had: it also lists rows that are not `IsEnable`, and rows whose `ExpireTs` was past before the account existed | MEASURED |
| 9 | `svrOpenTs` of `Dn_Login` | int64 | when the server opened | READ IN CODE (schema; the client counts from it, hu_game_common3.lua 39096-39108) |

**When an event opens**, by `ScheduleOpen.ScheduleType` (READ IN CODE, the client's own forecast, hu_game_common3.lua
39014-39180, except where a count is given). A row that is not `IsEnable` opens nothing: no entry had only such a row
(MEASURED, 0 of 141).

| Type | Opens | Evidence |
|---|---|---|
| 1, by date | at `StartDate`; with `IntervalDays` > 0 again every so many days | MEASURED (101 entries at `StartDate`, 15 at a repeat) |
| 2, by user | when the row's `Condition` is met; neither the tables nor the login state the time | MEASURED (15 entries) |
| 3, by server | `StartDays` days after `svrOpenTs`, not rounded | ASSUMED: the client counts so; no entry of this type was seen |
| 4, by war zone | `StartDays` days after `user.base.enterSeasonTs` rounded down to 00:00 UTC | MEASURED (8 of 8 entries) |
| 5, by revival | `StartDays` days after `user.revival.openTs` | ASSUMED: no entry of this type was seen |

An event opens with `StartDate` as its `openTs` also for an account that reaches it later (MEASURED: 2 of 2 entries by date
that are older than their account). ASSUMED: a dated row opens once its `Condition` is met before `ExpireTs`, else never,
and `ExpireTs` 0 is no limit. A late opening itself is not confirmed, and the rule is not settled for a row whose
`ExpireTs` was past before the account's first login: whether `scheduleOpenIDs` lists it says neither that it opened for
the account nor that it did not. ASSUMED: a dated row stays unlisted for an account that did not log in while it was open.
So a row that is missing after its `ExpireTs` does not show a wrong date; one that is missing at a login inside its span,
with the condition `true`, does (`tools.almanac score`).

### `1019/3` `btrecord.recommendBtRecord` and `1019/1` `btrecord.queryBtRecord` (the stage records)

The list request is `1019/3` (`Up_RecBtRecord {btGroupID, checkOwnedLineup}`) and the single-record request is
`1019/1` (a string, the record's id). The stage's records button is `OnClickBattleRecord` (hu_game_module5.lua
35781-35795), then `HandleRecordMapShow` (hu_game_common2.lua 263975, request at 264056); the list request is built at
hu_game_common2.lua 262834-262853. READ IN CODE.
9 of 9 list replies carry 10 records, MEASURED (3 captures). The click is locked
with `ed.lockClick(2, ...)` (unit ASSUMED seconds; `tools.fetch_records --pace` defaults to 2 s). `tools.fetch_records`
sends both through the client's own code (transport.md, "Sending as the client").

### `1112/1` `rank.openPanel` (a rank board)

The request holds the board's type (`enumx.RankBoardViewType`) and its parameters. The view that opens a board asks for it in
`RequestRankDatas`, which two classes define: `BaseRankBoardView`, which sends the request, and `MagicTalentTowerRankView`, which
sends nothing. That one builds the board itself from the panel of the mode (hu_game_module11.lua 183598-183655,
`MagicTalentTowerModel.CreateRankBoardSnapshot`, hu_game_common3.lua 339989). READ IN CODE; that there are only two is MEASURED (every
class of 1 pack). So the content of the board `MagicTalentTower` is in `magicTalentTower.openPanel`, and the server answers a request
for it with 15005 `RankTypeInvalid`, MEASURED (1 of 1 replies).

`gamelab/client/readings/boards.py` lists the types that `tools.scrape` asks for (`BOARDS`, 31, each one the client asks the server
for) and the others with the reason (`NOT_ASKED`): a guild's boards go through `rank.openMemberPanel` or need ids of the guild's
panels, `LocalArenaTopScore` goes through `localArena.queryTopScore`, and some need a span or a phase of their mode's panel.

### `1047/1` `tower_raid.openPanel` and `1047/3` `tower_raid.query` (Stellar Ascent)

`openPanel` takes the raid's id. Its reply holds the raid's state (`msg.TowerRaid`: the highest finished floor and the rewards taken)
and the team, and no reward (SCHEMA). The client's handler only stores it (READ IN CODE, `TowerRaidController.ReqOpenPanel`). Beside the
state override of a reply or a push it is the only message with the account's own floor: no login, board or player summary has it
(SCHEMA, 197 files). ASSUMED, by the client's handler alone: that the request changes nothing on the server.

`query` takes a player's uid and the raid's id, and its reply is the raid's id and that player's highest floor (SCHEMA). The client sends
it for the other members of the team only: its own floor it takes from its model (READ IN CODE, `TowerRaidController.RefreshMaxFloor` and
what it calls, hu_game_module8.lua 147679-147819).
