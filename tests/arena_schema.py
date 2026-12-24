"""Hand-built descriptor pool for the arena rebuild tests (OPT-42): only the fields tools.arena touches, with the real
message and enum names. Synthetic; no schema file is copied. One generic `Entry` stands in for the equipment, talent
and pet messages."""
from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

U32, I64, F32, MSG, BOOL, ENUM, U64 = 13, 3, 2, 11, 8, 14, 4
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

    build(f, msg)
    return f


def _enums(f, msg):
    e = f.enum_type.add(name="FormationType")
    for n, v in (("FormationType_None", 0), ("FormationType_LocalArena_Atk", 1), ("FormationType_LocalArena_Def", 2)):
        e.value.add(name=n, number=v)


def _msg_types(f, msg):
    msg("Entry", ("a", U32, ONE), ("b", U32, MANY))
    msg("Hero", ("tid", U32, ONE), ("level", U32, ONE))
    msg("Fairy", ("tid", U32, ONE), ("level", U32, ONE))
    msg("Avatar", ("id", U32, ONE), ("params", F32, MANY))
    msg("BtAvatarSet", ("gender", U32, ONE), ("curAvatars", MSG, MANY, "Avatar"))
    msg("BtFairy", ("uid", I64, ONE), ("fairyID", U32, ONE))
    msg("BtPlayerFairy", ("tid", U32, ONE), ("level", U32, ONE), ("arg", U32, ONE))
    msg("UnitKeyPlayer", ("uid", I64, ONE), ("hid", U32, ONE))
    msg("UnitKeySubordinate", ("uid", I64, ONE), ("tid", U32, ONE), ("superior", MSG, ONE, "UnitKey"))
    msg("UnitKeyCampPet", ("uid", I64, ONE), ("tid", U32, ONE))
    msg("UnitKey", ("player", MSG, ONE, "UnitKeyPlayer"), ("subordinate", MSG, ONE, "UnitKeySubordinate"),
        ("campPet", MSG, ONE, "UnitKeyCampPet"), oneof={"player", "subordinate", "campPet"})
    msg("SlotUnit", ("slotID", U32, ONE), ("unitKey", MSG, ONE, "UnitKey"))
    msg("FormationTeam", ("teamID", I64, ONE), ("slotUnits", MSG, MANY, "SlotUnit"),
        ("fairies", MSG, MANY, "BtFairy"), ("leader", MSG, ONE, "UnitKey"))
    msg("BtUser", ("uid", I64, ONE), ("heroes", MSG, MANY, "Hero"), ("jobEquips", MSG, MANY, "Entry"),
        ("fairies", MSG, MANY, "Fairy"), ("epJobEquips", MSG, MANY, "Entry"), ("campTalents", MSG, MANY, "Entry"),
        ("btAvatarSet", MSG, ONE, "BtAvatarSet"), ("voidRentHeroes", MSG, MANY, "Entry"),
        ("campPets", MSG, MANY, "Entry"), ("magicTalents", MSG, MANY, "Entry"))
    msg("BtPlayerSet", ("uid", I64, ONE), ("isLeader", BOOL, ONE), ("curAvatarSet", MSG, ONE, "BtAvatarSet"),
        ("heroes", MSG, MANY, "Hero"), ("jobEquips", MSG, MANY, "Entry"), ("fairies", MSG, MANY, "BtPlayerFairy"),
        ("epJobEquips", MSG, MANY, "Entry"), ("campTalents", MSG, MANY, "Entry"), ("campPets", MSG, MANY, "Entry"),
        ("magicTalents", MSG, MANY, "Entry"))
    msg("BtSelf", ("players", MSG, MANY, "BtPlayerSet"))
    msg("BtOppo", ("players", MSG, MANY, "BtPlayerSet"))
    msg("BtData", ("mode", U32, ONE), ("seed", U32, ONE), ("groupID", U32, ONE), ("self", MSG, ONE, "BtSelf"),
        ("oppo", MSG, ONE, "BtOppo"), ("stdLvID", U32, ONE), ("isBackstage", BOOL, ONE), ("realUID", I64, ONE))
    msg("BtOppoFormation", ("team", MSG, ONE, "FormationTeam"), oneof={"team"})
    msg("BtInputRound", ("roundID", U32, ONE), ("fieldTid", U32, ONE), ("sceneID", U32, ONE),
        ("self", MSG, ONE, "FormationTeam"), ("oppo", MSG, ONE, "BtOppoFormation"), ("ops", U64, MANY),
        ("selfGs", U64, ONE), ("oppoGs", U64, ONE))
    msg("BtInput", ("rounds", MSG, MANY, "BtInputRound"))
    msg("BtMsg", ("data", MSG, ONE, "BtData"), ("input", MSG, ONE, "BtInput"))


def _user_types(f, msg):
    msg("SlotSet", ("slotID", U32, ONE), ("avatars", MSG, MANY, ".msg.Avatar"))
    msg("Dn_Avatar", ("gender", U32, ONE), ("curSlotID", U32, ONE), ("slotSets", MSG, MANY, "SlotSet"))
    msg("Dn_EpEquip", ("jobEquips", MSG, MANY, ".msg.Entry"))
    msg("Dn_CampTalent", ("campTalents", MSG, MANY, ".msg.Entry"))
    msg("Dn_CampPet", ("campPets", MSG, MANY, ".msg.Entry"))
    msg("Dn_MagicTalent", ("talents", MSG, MANY, ".msg.Entry"))
    msg("Dn_Formation", ("type", ENUM, ONE, ".enumx.FormationType"), ("id", I64, ONE),
        ("formationTeams", MSG, MANY, ".msg.FormationTeam"))
    msg("Dn_User", ("uid", I64, ONE), ("heroes", MSG, MANY, ".msg.Hero"), ("jobEquips", MSG, MANY, ".msg.Entry"),
        ("avatar", MSG, ONE, "Dn_Avatar"), ("fairies", MSG, MANY, ".msg.Fairy"), ("epEquip", MSG, ONE, "Dn_EpEquip"),
        ("campTalent", MSG, ONE, "Dn_CampTalent"), ("campPet", MSG, ONE, "Dn_CampPet"),
        ("magicTalent", MSG, ONE, "Dn_MagicTalent"), ("formations", MSG, MANY, "Dn_Formation"))


def _arena_types(f, msg):
    msg("OppoUser", ("btUser", MSG, ONE, ".msg.BtUser"), ("formations", MSG, MANY, ".msg.FormationTeam"),
        ("battleGroup", U32, ONE), ("rank", I64, ONE), ("score", I64, ONE))
    msg("OppoRobot", ("robotID", U32, ONE), ("score", I64, ONE))
    msg("OppoEntry", ("user", MSG, ONE, "OppoUser"), ("robot", MSG, ONE, "OppoRobot"), oneof={"user", "robot"})


def pool():
    """The descriptor pool of the synthetic messages (`msg.*`, `cs_common.*`, `enumx.FormationType`)."""
    p = descriptor_pool.DescriptorPool()
    p.Add(_file("t_enumx.proto", "enumx", [], _enums))
    p.Add(_file("t_msg.proto", "msg", [], _msg_types))
    p.Add(_file("t_cs_common.proto", "cs_common", ["t_msg.proto", "t_enumx.proto"], _user_types))
    p.Add(_file("t_local_arena.proto", "local_arena", ["t_msg.proto"], _arena_types))
    return p


def classes(p=None):
    """A callable from a full message name to its class."""
    p = p or pool()
    cache = {}

    def cls(name):
        if name not in cache:
            cache[name] = message_factory.GetMessageClass(p.FindMessageTypeByName(name))
        return cache[name]
    return cls
