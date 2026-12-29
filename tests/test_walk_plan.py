"""tools.replay_battles.find_battles and tools.lineup._find skip what the schemas say cannot hold a hit, and still find
exactly what a walk of every field finds: on a hand-built schema with a loop, a map and a list, and on every capture."""
import unittest
from pathlib import Path

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

from tools import lineup
from tools import replay_battles as rb


def walk_all(m, path=""):
    """find_battles as it was: into every field of every message."""
    fields = {f.message_type.full_name: f for f in m.DESCRIPTOR.fields
              if f.message_type is not None and f.label != f.LABEL_REPEATED}
    d, o = fields.get("msg.BtData"), fields.get("msg.BtOutput")
    if d and o and m.HasField(d.name) and m.HasField(o.name):
        yield path, getattr(m, d.name), getattr(m, o.name)
    for f, v in m.ListFields():
        if f.message_type is None or f.message_type.GetOptions().map_entry:
            continue
        repeated = f.label == f.LABEL_REPEATED
        for i, x in enumerate(v if repeated else [v]):
            yield from walk_all(x, f"{path}.{f.name}" + (f"[{i}]" if repeated else ""))


def find_all(m, type_name):
    """lineup._find as it was."""
    if m.DESCRIPTOR.full_name == type_name:
        yield m
        return
    for f, v in m.ListFields():
        if f.message_type is None or f.message_type.GetOptions().map_entry:
            continue
        for x in (v if f.label == f.LABEL_REPEATED else [v]):
            yield from find_all(x, type_name)


def shown(found):
    return [(path, d.SerializeToString(), o.SerializeToString()) for path, d, o in found]


def classes():
    f = descriptor_pb2.FileDescriptorProto(name="w.proto", package="msg", syntax="proto3")
    T = descriptor_pb2.FieldDescriptorProto

    def msg(name, *fields):
        m = f.message_type.add(name=name)
        for fname, num, type_name, rep in fields:
            m.field.add(name=fname, number=num, type=T.TYPE_MESSAGE if type_name else T.TYPE_UINT32, type_name=type_name,
                        label=T.LABEL_REPEATED if rep else T.LABEL_OPTIONAL)
        return m

    msg("BtData", ("seed", 1, None, False))
    msg("BtOutput", ("result", 1, None, False))
    msg("Battle", ("data", 1, ".msg.BtData", False), ("output", 2, ".msg.BtOutput", False),
        ("again", 3, ".msg.Battle", False))                                # a battle inside a battle, and a loop
    msg("Many", ("data", 1, ".msg.BtData", True), ("output", 2, ".msg.BtOutput", False))   # a list of data: no battle
    msg("Plain", ("n", 1, None, False), ("more", 2, ".msg.Plain", True))  # leads nowhere, and loops
    msg("Tree", ("kids", 1, ".msg.Tree", True), ("leaf", 2, ".msg.Battle", False), ("plain", 3, ".msg.Plain", False))
    holder = msg("Holder", ("tree", 1, ".msg.Tree", False), ("many", 2, ".msg.Many", False), ("plain", 3, ".msg.Plain", True),
                 ("list", 4, ".msg.Battle", True), ("byKey", 5, ".msg.Holder.ByKeyEntry", True))
    entry = holder.nested_type.add(name="ByKeyEntry")                      # a map's values are not walked
    entry.options.map_entry = True
    entry.field.add(name="key", number=1, type=T.TYPE_UINT32, label=T.LABEL_OPTIONAL)
    entry.field.add(name="value", number=2, type=T.TYPE_MESSAGE, type_name=".msg.Battle", label=T.LABEL_OPTIONAL)
    p = descriptor_pool.DescriptorPool()
    p.Add(f)
    return {n: message_factory.GetMessageClass(p.FindMessageTypeByName(f"msg.{n}"))
            for n in ("Holder", "Plain", "Battle", "Tree")}


def battle(b, seed):
    b.data.seed, b.output.result = seed, 1
    return b


class WalkPlanTest(unittest.TestCase):
    def setUp(self):
        self.cls = classes()
        h = self.cls["Holder"]()
        battle(h.tree.leaf, 1)
        battle(h.tree.leaf.again, 2)
        battle(h.tree.kids.add().kids.add().leaf, 3)
        h.tree.kids.add().leaf.data.seed = 4                    # data alone
        h.tree.plain.more.add().n = 5
        h.many.data.add().seed = 6
        h.many.output.result = 1
        h.plain.add().more.add().n = 7
        battle(h.list.add(), 8)
        battle(h.list.add().again.again, 9)
        battle(h.byKey[1], 10)
        self.holder = h

    def test_the_battles_found_are_those_of_a_walk_of_every_field(self):
        found = shown(rb.find_battles(self.holder))
        self.assertEqual(found, shown(walk_all(self.holder)))
        self.assertEqual([path for path, _, _ in found],
                         [".tree.kids[0].kids[0].leaf", ".tree.leaf", ".tree.leaf.again", ".list[0]", ".list[1].again.again"])
        self.assertEqual(shown(rb.find_battles(self.holder.tree.leaf, "x")), shown(walk_all(self.holder.tree.leaf, "x")))

    def test_a_type_that_leads_to_no_battle_is_not_entered(self):
        plain = self.cls["Plain"]()
        plain.more.add().more.add().n = 1
        self.assertEqual(rb._battle_plan(plain.DESCRIPTOR), (None, {}))
        self.assertEqual(list(rb.find_battles(plain)), [])
        own, down = rb._battle_plan(self.holder.DESCRIPTOR)
        self.assertEqual((own, down), (None, {1: False, 4: True}))          # not `many`, `plain` or the map

    def test_find_gives_the_messages_of_a_walk_of_every_field(self):
        for name in ("msg.Battle", "msg.Plain", "msg.BtData", "msg.Holder", "msg.None"):
            self.assertEqual([m.SerializeToString() for m in lineup._find(self.holder, name)],
                             [m.SerializeToString() for m in find_all(self.holder, name)], name)
        self.assertEqual(len(list(lineup._find(self.holder, "msg.Battle"))), 5)   # a battle found is not entered

    def test_two_schemas_with_the_same_names_keep_their_own_answers(self):
        other = classes()["Plain"]()
        self.assertIsNot(other.DESCRIPTOR, self.cls["Plain"].DESCRIPTOR)
        self.assertEqual(list(rb.find_battles(other)), [])

    def test_every_reply_of_every_capture_gives_what_a_walk_of_every_field_gives(self):
        from gamelab.paths import work_dir
        from gamelab.server import codec
        from gamelab.sim import host
        root = work_dir("captures")
        key = codec.request_key()
        if not host.available() or key is None or not root.is_dir():
            self.skipTest("no decoded pack, request key or captures in the work folder")
        streams = sorted(root.rglob("*_dn.bin"))
        if not streams:
            self.skipTest("no reply streams in the work folder")
        pool, same, messages, battles, users = host.pool(), 0, 0, 0, 0
        for stream in streams:
            for m in lineup._messages(stream, pool, key, "cs.Dn"):
                messages += 1
                new = shown(rb.find_battles(m))
                found = [u.SerializeToString() for u in lineup._find(m, "cs_common.Dn_User")]
                same += new == shown(walk_all(m)) and found == [u.SerializeToString() for u in find_all(m, "cs_common.Dn_User")]
                battles += len(new)
                users += len(found)
        self.assertEqual(same, messages, f"{same} of {messages} replies give the same battles and logins both ways")
        self.assertGreater(battles, 0)
        self.assertGreater(users, 0)
