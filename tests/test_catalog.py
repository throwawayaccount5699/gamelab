"""tools.catalog on hand-built schemas: the cs.Up / cs.Dn / push.Push layout of LD-4, with one action whose
response number differs from its request's (as `therapy` and `guild_vault` do on iOS 1.8.21)."""
import tempfile
import unittest
from pathlib import Path

from gamelab.wire import f_bytes, f_str
from tests.protobuf_samples import field
from tools import catalog

MSG, U32 = 11, 13


def message(name, *fields, oneof=None):
    return f_bytes(4, f_str(1, name) + b"".join(fields) + (f_bytes(8, f_str(1, oneof)) if oneof else b""))


def proto(name, package, *messages):
    return f_str(1, name) + f_str(2, package) + b"".join(messages) + f_str(12, "proto3")


def schemas():
    cs = proto("cs/cs.proto", "cs",
               message("Up", field("cliSeq", 1, U32), field("shop", 1001, MSG, type_name=".shop.Up_Union",
                                                            oneof_index=0), oneof="req"),
               message("Dn", field("cliSeq", 1, U32), field("shop", 1001, MSG, type_name=".shop.Dn_Union",
                                                            oneof_index=0), oneof="reply"))
    shop = proto("cs/shop/shop.proto", "shop",
                 message("Up_Union", field("buy", 1, MSG, type_name=".shop.Up_Buy", oneof_index=0),
                         field("refresh", 2, U32, oneof_index=0), oneof="body"),
                 message("Dn_Union", field("buy", 1, MSG, type_name=".shop.Dn_Buy", oneof_index=0),
                         field("refresh", 3, U32, oneof_index=0), oneof="body"),
                 message("Up_Buy", field("id", 1, U32)), message("Dn_Buy", field("id", 1, U32)),
                 message("Push", field("id", 1, U32)),
                 message("Push2", field("svrSeq", 1, U32), field("opened", 2, U32, oneof_index=0),
                         field("closed", 3, MSG, type_name=".shop.Up_Buy", oneof_index=0), oneof="body"))
    push = proto("cs/push/push.proto", "push",
                 message("Push", field("svrSeq", 1, U32), field("newFriendID", 11, 3, oneof_index=0),
                         field("shop", 12, MSG, type_name=".shop.Push", oneof_index=0),
                         field("shopEvents", 13, MSG, type_name=".shop.Push2", oneof_index=0), oneof="body"))
    return {"cs_cs.pb": cs, "cs_shop_shop.pb": shop, "cs_push_push.pb": push}


class Catalog(unittest.TestCase):
    def setUp(self):
        with tempfile.TemporaryDirectory() as d:
            for name, b in schemas().items():
                (Path(d) / name).write_bytes(b)
            self.rows = catalog.rows(catalog.load(d))

    def test_rows(self):
        self.assertEqual(catalog.render(self.rows), [
            "| `1001/1` | `shop.buy` (`shop.Up_Buy`) | C→S | `1001/1` | shop | SCHEMA | `cs/shop/shop.proto` |",
            "| `1001/1` | `shop.buy` (`shop.Dn_Buy`) | S→C | `1001/1` | shop | SCHEMA | `cs/shop/shop.proto` |",
            "| `1001/2` | `shop.refresh` (`uint32`) | C→S | `1001/3` | shop | SCHEMA | `cs/shop/shop.proto` |",
            "| `1001/3` | `shop.refresh` (`uint32`) | S→C | `1001/2` | shop | SCHEMA | `cs/shop/shop.proto` |",
            "| `push/11` | `push.newFriendID` (`int64`) | push | none | push | SCHEMA | `cs/push/push.proto` |",
            "| `push/12` | `push.shop` (`shop.Push`) | push | none | shop | SCHEMA | `cs/push/push.proto` |",
            "| `push/13` | `push.shopEvents` (`shop.Push2`) | push | none | shop | SCHEMA | `cs/push/push.proto` |",
            "| `push/13/2` | `shop.opened` (`uint32`) | push | none | shop | SCHEMA | `cs/shop/shop.proto` |",
            "| `push/13/3` | `shop.closed` (`shop.Up_Buy`) | push | none | shop | SCHEMA | `cs/shop/shop.proto` |",
        ])

    def test_summary(self):
        s = catalog.summary(self.rows)
        self.assertIn("2 of 2 requests have a response with the same action name, 1 of them at the same numbers", s)
        self.assertIn("shop.refresh 1001/2→1001/3", s)
        self.assertIn("3 pushes, 2 inner push actions in 1 module push messages", s)


    def test_base_and_note_list_only_new_rows(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as base, tempfile.TemporaryDirectory() as newer:
            for name, b in schemas().items():
                (Path(base) / name).write_bytes(b)
                (Path(newer) / name).write_bytes(b)
            shop = proto("cs/shop/shop.proto", "shop",
                         message("Up_Union", field("buy", 1, MSG, type_name=".shop.Up_Buy", oneof_index=0),
                                 field("refresh", 2, U32, oneof_index=0), field("sell", 4, U32, oneof_index=0),
                                 oneof="body"),
                         message("Dn_Union", field("buy", 1, MSG, type_name=".shop.Dn_Buy", oneof_index=0),
                                 field("refresh", 3, U32, oneof_index=0), field("sell", 4, U32, oneof_index=0),
                                 oneof="body"),
                         message("Up_Buy", field("id", 1, U32)), message("Dn_Buy", field("id", 1, U32)),
                         message("Push", field("id", 1, U32)))
            (Path(newer) / "cs_shop_shop.pb").write_bytes(shop)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                catalog.main([newer, "--base", base, "--note", "newer only"])
        self.assertEqual(out.getvalue().splitlines(), [
            "| `1001/4` | `shop.sell` (`uint32`) | C→S | `1001/4` | shop | SCHEMA | `cs/shop/shop.proto` (newer only) |",
            "| `1001/4` | `shop.sell` (`uint32`) | S→C | `1001/4` | shop | SCHEMA | `cs/shop/shop.proto` (newer only) |",
        ])

    def test_base_keeps_the_pair_of_a_one_sided_addition(self):
        # the newer schemas add only the response of an action the base already requests: its pair is the base row
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as base, tempfile.TemporaryDirectory() as newer:
            older = {n: b for n, b in schemas().items()}
            older["cs_shop_shop.pb"] = proto("cs/shop/shop.proto", "shop",
                message("Up_Union", field("buy", 1, MSG, type_name=".shop.Up_Buy", oneof_index=0),
                        field("refresh", 2, U32, oneof_index=0), oneof="body"),
                message("Dn_Union", field("buy", 1, MSG, type_name=".shop.Dn_Buy", oneof_index=0), oneof="body"),
                message("Up_Buy", field("id", 1, U32)), message("Dn_Buy", field("id", 1, U32)),
                message("Push", field("id", 1, U32)),
                message("Push2", field("svrSeq", 1, U32), field("opened", 2, U32, oneof_index=0),
                        field("closed", 3, MSG, type_name=".shop.Up_Buy", oneof_index=0), oneof="body"))
            for name, b in older.items():
                (Path(base) / name).write_bytes(b)
            for name, b in schemas().items():
                (Path(newer) / name).write_bytes(b)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                catalog.main([newer, "--base", base])
        self.assertEqual(out.getvalue().splitlines(), [
            "| `1001/3` | `shop.refresh` (`uint32`) | S→C | `1001/2` | shop | SCHEMA | `cs/shop/shop.proto` |"])


if __name__ == "__main__":
    unittest.main()
