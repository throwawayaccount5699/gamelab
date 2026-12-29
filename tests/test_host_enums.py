"""gamelab.sim.host.enum_source: the enum table that Lua reads from text equals the one filled from Python value by value."""
import unittest
from unittest import mock

from gamelab.sim import host

ENUMS = {
    ".enumx.Result": [("Result_None", 0), ("Result_Win", 1), ("Result_Lose", 2), ("Result_Victory", 1)],  # two names, one number
    ".errorx.Code": [("Code_Bad", -1), ("Code_Ok", 0)],
    '.odd."name\\': [("with space", 7), ("caf\u00e9", 8)],
    ".enumx.Empty": [],
}


def filled(lua, enums):
    """How the table was made before: from Python, one value at a time."""
    pe = lua.table()
    for t, fields in enums.items():
        by, idx = lua.table(), lua.table()
        for i, (n, v) in enumerate(fields, 1):
            by[n], idx[n] = v, i
            if v not in by:
                by[v] = n
        pe[t] = lua.table_from({"list": lua.table_from([lua.table_from(f) for f in fields]), "by": by, "idx": idx})
    return pe


def plain(value):
    """A Lua table as dicts all the way down, with each key's Lua type kept apart (1 is not "1")."""
    if hasattr(value, "items") and not isinstance(value, dict):
        return {(type(k).__name__, k): plain(v) for k, v in value.items()}
    return (type(value).__name__, value)


def runtime():
    from lupa import lua54
    return lua54.LuaRuntime(register_eval=False, register_builtins=False)


class EnumSourceTest(unittest.TestCase):
    def test_the_text_gives_the_table_that_filling_gave(self):
        lua = runtime()
        self.assertEqual(plain(lua.execute(host.enum_source(ENUMS))), plain(filled(lua, ENUMS)))

    def test_what_lua_pb_reads(self):
        e = runtime().execute(host.enum_source(ENUMS))
        result = e[".enumx.Result"]
        self.assertEqual([(row[1], row[2]) for row in result.list.values()], ENUMS[".enumx.Result"])
        self.assertEqual((result.by["Result_Victory"], result.by[1], result.idx["Result_Victory"]), (1, "Result_Win", 4))
        self.assertEqual((e[".errorx.Code"].by[-1], e[".errorx.Code"].by["Code_Bad"]), ("Code_Bad", -1))
        self.assertEqual((e['.odd."name\\'].by[8], e['.odd."name\\'].idx["with space"]), ("caf\u00e9", 1))
        self.assertEqual(len(e[".enumx.Empty"].list), 0)

    def test_every_enum_of_the_schemas_is_equal_both_ways(self):
        if not host.available():
            self.skipTest("no decoded pack in the work folder")
        enums, lua = host._enums(), runtime()
        new, old = lua.execute(host.enum_source(enums)), filled(lua, enums)
        equal = sum(plain(new[t]) == plain(old[t]) for t in enums)
        self.assertEqual((equal, len(list(new.keys()))), (len(enums), len(enums)), f"{equal} of {len(enums)} enums equal")
        self.assertGreater(len(enums), 0)


class EnumTextIsOfItsEnumsTest(unittest.TestCase):
    def test_other_enums_get_their_own_text_and_the_first_get_theirs_back(self):
        other = {".enumx.Result": [("Result_Only", 5)]}
        with mock.patch.object(host, "_enums", lambda: ENUMS):
            first = host._enum_source()
            self.assertIs(host._enum_source(), first)                      # written once
        with mock.patch.object(host, "_enums", lambda: other):
            self.assertEqual(host._enum_source(), host.enum_source(other))
        with mock.patch.object(host, "_enums", dict):                       # a made-up pack with no enums
            self.assertEqual(runtime().execute(host._enum_source()).__len__(), 0)
        with mock.patch.object(host, "_enums", lambda: dict(ENUMS)):
            self.assertEqual(host._enum_source(), first)
