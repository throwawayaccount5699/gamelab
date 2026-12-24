"""Synthetic FileDescriptorProtos built by hand with gamelab.wire (no game data, no protobuf package needed)."""
from gamelab.wire import f_bytes, f_str, f_varint


def field(name, number, type_, label=1, type_name=None, oneof_index=None, proto3_optional=False):
    b = f_str(1, name) + f_varint(3, number) + f_varint(4, label) + f_varint(5, type_)
    if type_name:
        b += f_str(6, type_name)
    if oneof_index is not None:
        b += f_varint(9, oneof_index)
    if proto3_optional:
        b += f_varint(17, 1)
    return f_bytes(2, b)


def battle_proto():
    """battle.proto: enum Element, message Unit, message BattleResult with a map, a oneof and a nested message."""
    element = f_bytes(5, f_str(1, "Element") + f_bytes(2, f_str(1, "NONE") + f_varint(2, 0))
                      + f_bytes(2, f_str(1, "FIRE") + f_varint(2, 1)) + f_bytes(2, f_str(1, "BAD") + f_varint(2, -1)))
    unit = f_bytes(4, f_str(1, "Unit") + field("uid", 1, 3) + field("hp", 2, 5)
                   + field("element", 3, 14, type_name=".demo.Element")
                   + field("tags", 4, 9, label=3) + field("nick", 5, 9, oneof_index=0, proto3_optional=True)
                   + f_bytes(8, f_str(1, "_nick")))
    entry = f_bytes(3, f_str(1, "DamageEntry") + field("key", 1, 3) + field("value", 2, 5) + f_bytes(7, f_varint(7, 1)))
    turn = f_bytes(3, f_str(1, "Turn") + field("n", 1, 13))
    result = f_bytes(4, f_str(1, "BattleResult") + entry + turn + field("units", 1, 11, 3, ".demo.Unit")
                     + field("damage", 2, 11, 3, ".demo.BattleResult.DamageEntry")
                     + field("win", 3, 8, oneof_index=0) + field("reason", 4, 9, oneof_index=0)
                     + f_bytes(8, f_str(1, "outcome")) + field("turns", 5, 11, 3, ".demo.BattleResult.Turn"))
    service = f_bytes(6, f_str(1, "Battle") + f_bytes(2, f_str(1, "Fight") + f_str(2, ".demo.Unit")
                                                     + f_str(3, ".demo.BattleResult")))
    return f_str(1, "battle.proto") + f_str(2, "demo") + element + unit + result + service + f_str(12, "proto3")
