"""Hand-built descriptor pool for the campaign battle tests (SRV-16): only the fields gamelab.server.battle and its
handlers touch, with the real message names. Synthetic; no schema file is copied. One generic `Entry` stands in for
the equipment, talent and pet messages, enums are plain uint32."""
from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

U32, U64, I64, F32, MSG, BOOL = 13, 4, 3, 2, 11, 8
ONE, MANY = 1, 3


def _file(name, package, deps, build):
    f = descriptor_pb2.FileDescriptorProto(name=name, package=package, syntax="proto3", dependency=deps)

    def msg(mname, *fields, oneof=None):
        m = f.message_type.add(name=mname)
        if oneof:
            m.oneof_decl.add(name="body")
        for i, (fname, typ, label, *ref) in enumerate(fields, 1):
            kw = {"type_name": ref[0] if ref[0].startswith(".") else "." + package + "." + ref[0]} if ref else {}
            fd = m.field.add(name=fname, number=i, type=typ, label=label, **kw)
            if oneof and fname in oneof:
                fd.oneof_index = 0

    build(msg)
    return f


def _msg_types(msg):
    msg("Entry", ("a", U32, ONE), ("b", U32, MANY))
    msg("Hero", ("tid", U32, ONE), ("level", U32, ONE))
    msg("Avatar", ("id", U32, ONE), ("params", F32, MANY))
    msg("BtAvatarSet", ("gender", U32, ONE), ("curAvatars", MSG, MANY, "Avatar"))
    msg("BtFairy", ("uid", I64, ONE), ("fairyID", U32, ONE))
    msg("BtPlayerFairy", ("tid", U32, ONE), ("level", U32, ONE))
    msg("BtBuff", ("id", U32, ONE), ("params", U32, MANY))
    msg("UnitKeyPlayer", ("uid", I64, ONE), ("hid", U32, ONE))
    msg("UnitKey", ("player", MSG, ONE, "UnitKeyPlayer"), ("staticUnitID", U32, ONE),
        ("monster", U32, ONE), oneof={"player", "staticUnitID", "monster"})
    msg("SlotUnit", ("slotID", U32, ONE), ("unitKey", MSG, ONE, "UnitKey"))
    msg("FormationTeam", ("teamID", I64, ONE), ("slotUnits", MSG, MANY, "SlotUnit"),
        ("fairies", MSG, MANY, "BtFairy"))
    msg("BtPlayerSet", ("uid", I64, ONE), ("isLeader", BOOL, ONE), ("curAvatarSet", MSG, ONE, "BtAvatarSet"),
        ("heroes", MSG, MANY, "Hero"), ("buffs", MSG, MANY, "BtBuff"), ("jobEquips", MSG, MANY, "Entry"),
        ("fairies", MSG, MANY, "BtPlayerFairy"), ("epJobEquips", MSG, MANY, "Entry"),
        ("campTalents", MSG, MANY, "Entry"), ("campPets", MSG, MANY, "Entry"), ("magicTalents", MSG, MANY, "Entry"))
    msg("BtSelf", ("players", MSG, MANY, "BtPlayerSet"))
    msg("BtOppo", ("players", MSG, MANY, "BtPlayerSet"))
    msg("BtData", ("mode", U32, ONE), ("seed", U32, ONE), ("groupID", U32, ONE), ("self", MSG, ONE, "BtSelf"),
        ("oppo", MSG, ONE, "BtOppo"), ("influenceID", U32, ONE), ("attrRuleID", U32, ONE), ("realUID", I64, ONE))
    msg("BtMonster", ("teamID", I64, ONE), ("monsterWaveIDs", U32, MANY))
    msg("BtOppoFormation", ("monster", MSG, ONE, "BtMonster"), ("team", MSG, ONE, "FormationTeam"),
        oneof={"monster", "team"})
    msg("BtInputRound", ("roundID", U32, ONE), ("fieldTid", U32, ONE), ("sceneID", U32, ONE),
        ("self", MSG, ONE, "FormationTeam"), ("oppo", MSG, ONE, "BtOppoFormation"), ("ops", U64, MANY),
        ("oppoGs", U64, ONE), ("result", U32, ONE), ("damage", I64, ONE))
    msg("BtEndBattleRound", ("roundID", U32, ONE), ("fieldTid", U32, ONE), ("ops", U64, MANY),
        ("result", U32, ONE), ("damage", I64, ONE))
    msg("BtInput", ("result", U32, ONE), ("damage", I64, ONE), ("rounds", MSG, MANY, "BtInputRound"))
    msg("BtOutputItem", ("id", U32, ONE), ("blob", 12, ONE))
    msg("BtOutput", ("result", U32, ONE), ("damage", I64, ONE), ("battleSecs", U32, ONE),
        ("btSvrVersion", U64, ONE), ("items", MSG, MANY, "BtOutputItem"), ("control", U32, ONE))
    msg("BtMsg", ("data", MSG, ONE, "BtData"), ("input", MSG, ONE, "BtInput"), ("output", MSG, ONE, "BtOutput"))


def _user_types(msg):
    msg("Fairy", ("tid", U32, ONE), ("level", U32, ONE))
    msg("SlotSet", ("slotID", U32, ONE), ("avatars", MSG, MANY, ".msg.Avatar"))
    msg("Dn_Avatar", ("gender", U32, ONE), ("curSlotID", U32, ONE), ("slotSets", MSG, MANY, "SlotSet"))
    msg("Dn_EpEquip", ("jobEquips", MSG, MANY, ".msg.Entry"))
    msg("Dn_CampTalent", ("campTalents", MSG, MANY, ".msg.Entry"))
    msg("Dn_CampPet", ("campPets", MSG, MANY, ".msg.Entry"))
    msg("Dn_MagicTalent", ("talents", MSG, MANY, ".msg.Entry"))
    msg("Dn_User", ("uid", I64, ONE), ("heroes", MSG, MANY, ".msg.Hero"), ("jobEquips", MSG, MANY, ".msg.Entry"),
        ("avatar", MSG, ONE, "Dn_Avatar"), ("fairies", MSG, MANY, "Fairy"), ("epEquip", MSG, ONE, "Dn_EpEquip"),
        ("campTalent", MSG, ONE, "Dn_CampTalent"), ("campPet", MSG, ONE, "Dn_CampPet"),
        ("magicTalent", MSG, ONE, "Dn_MagicTalent"))


def classes():
    """A callable from a full message name ("msg.BtData", "cs_common.Dn_User") to its class."""
    pool = descriptor_pool.DescriptorPool()
    pool.Add(_file("t_msg.proto", "msg", [], _msg_types))
    pool.Add(_file("t_cs_common.proto", "cs_common", ["t_msg.proto"], _user_types))
    cache = {}

    def cls(name):
        if name not in cache:
            cache[name] = message_factory.GetMessageClass(pool.FindMessageTypeByName(name))
        return cache[name]
    return cls
