"""gamelab.web.clientlua on a bare lupa runtime with a hand-written `ed` and `T` of the client's shape (invented
strings, a table from langdb.build). No game files; skips without lupa."""
import unittest
from unittest import mock

from gamelab import langdb
from gamelab.web import clientlua

try:
    from lupa import lua54
except ImportError:  # pragma: no cover
    lua54 = None

CN_A, EN_A = "甲乙", "Alpha Beta"
CN_EMPTY = "丙丁"
CN_MISS = "戊己"

# Same shape as the client: ed.setLanguageDb stores ed.reloadConfig(name) as the reader; T calls reader.ByID(text)
# and reads .TEXT, falling back to the text itself.
BARE = """
LOGS = {}
local reader
ed = {}
ed.reloadConfig = function(name) return nil end
ed.setLanguageDb = function(name) reader = ed.reloadConfig(name) end
function T(key, text)
  if text == nil or text == '' then return '' end
  local r = reader and reader.ByID(text)
  if r then return r.TEXT or r end
  return text
end
"""


def table():
    return langdb.build([(langdb.text_key(CN_A), EN_A), (langdb.text_key(CN_EMPTY), "")])


@unittest.skipIf(lua54 is None, "lupa not installed")
class ClientLuaTest(unittest.TestCase):
    def runtime(self, code=BARE):
        lua = lua54.LuaRuntime()
        lua.execute(code)
        return lua

    def test_install_translates_and_counts(self):
        lua = self.runtime()
        c = clientlua.install_text(lua, langdb.parse(table()))
        self.assertEqual(lua.eval("T")("k", CN_A), EN_A)
        self.assertEqual(lua.eval("T")("k", CN_MISS), CN_MISS)
        self.assertEqual((c["calls"], c["hits"]), (2, 1))

    def test_table_none_installs_nothing(self):
        lua = self.runtime()
        c = clientlua.install_text(lua, None)
        self.assertEqual(lua.eval("T")("k", CN_A), CN_A)
        self.assertEqual(c, {"calls": 0, "hits": 0})

    def test_empty_english_row_is_no_hit(self):
        lua = self.runtime()
        c = clientlua.install_text(lua, langdb.parse(table()))
        self.assertEqual(lua.eval("T")("k", CN_EMPTY), CN_EMPTY)
        self.assertEqual(c["hits"], 0)

    def test_lookup_given_non_string_is_nil(self):
        lua = self.runtime()
        clientlua.install_text(lua, langdb.parse(table()))
        reader = lua.eval("function() local r = ed.reloadConfig; return r end")()
        self.assertIsNotNone(reader)  # restored original, not our function
        self.assertIsNone(lua.eval("ed.reloadConfig('x')"))
        # the reader function itself: reach it through T with a number and nil
        self.assertEqual(lua.eval("T")("k", 5), 5)
        self.assertEqual(lua.eval("T")("k", None), "")

    def test_missing_globals(self):
        lua = lua54.LuaRuntime()
        lua.execute("ed = {}")
        with self.assertRaises(clientlua.ClientError):
            clientlua.install_text(lua, langdb.parse(table()))
        lua = self.runtime()
        lua.execute("ed.reloadConfig = nil")
        with self.assertRaises(clientlua.ClientError):
            clientlua.install_text(lua, langdb.parse(table()))

    def test_reload_config_restored_when_set_language_db_raises(self):
        lua = self.runtime()
        lua.execute("ed.setLanguageDb = function() error('boom') end; ORIG = ed.reloadConfig")
        with self.assertRaises(clientlua.ClientError):
            clientlua.install_text(lua, langdb.parse(table()))
        self.assertTrue(lua.eval("ed.reloadConfig == ORIG"))

    def test_reload_config_restored_on_success(self):
        lua = self.runtime()
        lua.execute("ORIG = ed.reloadConfig")
        clientlua.install_text(lua, langdb.parse(table()))
        self.assertTrue(lua.eval("ed.reloadConfig == ORIG"))

    def test_t_that_ignores_the_table_is_caught(self):
        lua = self.runtime(BARE + "\nfunction T(key, text) return text end")
        with self.assertRaisesRegex(clientlua.ClientError, "does not read"):
            clientlua.install_text(lua, langdb.parse(table()))

    def test_reset_by_a_later_set_language_db(self):
        """The order rule: another setLanguageDb call after the install loses the reader."""
        lua = self.runtime()
        clientlua.install_text(lua, langdb.parse(table()))
        lua.execute("ed.setLanguageDb('LanguageDbEN')")
        self.assertEqual(lua.eval("T")("k", CN_A), CN_A)

    def test_set_env(self):
        lua = self.runtime()
        clientlua.set_env(lua, True, 101)
        self.assertTrue(lua.eval("ed.isClientInEp()"))
        self.assertEqual(lua.eval("ed.getClientSeasonType()"), 101)
        self.assertEqual(lua.eval("ed.getServerTime()"), clientlua.DISPLAY_TIME)

    def test_call_results_and_log_rules(self):
        lua = self.runtime("LOGS = {'E before the call'}")
        ok = lua.eval("function(a, b) return a + b, 'x' end")
        self.assertEqual(clientlua.call(lua, ok, 1, 2), (3, "x"))
        lua.execute("function logE() LOGS[#LOGS + 1] = 'E bad'; return 1 end")
        with self.assertRaises(clientlua.ClientError):
            clientlua.call(lua, lua.eval("logE"))
        lua.execute("function logA() LOGS[#LOGS + 1] = 'A assert'; return 1 end")
        with self.assertRaises(clientlua.ClientError):
            clientlua.call(lua, lua.eval("logA"))
        lua.execute("function logC() LOGS[#LOGS + 1] = 'C client'; return 7 end")
        self.assertEqual(clientlua.call(lua, lua.eval("logC")), (7,))
        with self.assertRaises(clientlua.ClientError):
            clientlua.call(lua, lua.eval("function() error('x') end"))


GENDER_LUA = """
enum = {AvatarGender = {Male = 1, Female = 2, None = 0}, GenderLocal = {Avatar = 5}}
function _T(key) return T('k', key) end
local tags = {[1] = 'male', [2] = 'female'}
ed.applyGenderMultilanguage = function(s, g, kind)
  local tag = tags[g]
  local out, n = s:gsub('<key:keyGender([^>]*)>', function(x) return '<key:' .. tag .. x .. '>' end)
  if n > 0 then return out end
  out, n = s:gsub('<key:(dialog[A-Za-z0-9_]*)>$', '<key:' .. tag .. '_%1>')
  if n > 0 then return out end
  return s .. '<key:' .. tag .. '>'
end
"""


@unittest.skipIf(lua54 is None, "lupa not installed")
class GenderTextTest(unittest.TestCase):
    def runtime(self, extra=GENDER_LUA):
        lua = lua54.LuaRuntime()
        lua.execute(BARE + extra)
        pairs = [(langdb.text_key(CN_A + "<key:male>"), "He said"), (langdb.text_key(CN_A + "<key:female>"), "She said"),
                 (langdb.text_key(CN_A + "<key:male_dialog7>"), "Dialog he")]
        clientlua.install_text(lua, langdb.parse(langdb.build(pairs)))
        return lua

    def test_both_genders_through_the_client_functions(self):
        lua = self.runtime()
        self.assertEqual(clientlua.gender_text(lua, CN_A, "male"), "He said")
        self.assertEqual(clientlua.gender_text(lua, CN_A, "female"), "She said")
        self.assertEqual(clientlua.gender_pair(lua, CN_A + "<key:dialog7>", "male"),
                         (CN_A + "<key:male_dialog7>", "Dialog he"))

    def test_a_miss_returns_the_source_with_the_token_stripped_by_T(self):
        lua = self.runtime(GENDER_LUA + "\nfunction _T(key) return (T('k', key):gsub('<key:.->', '')) end")
        self.assertEqual(clientlua.gender_text(lua, CN_MISS, "male"), CN_MISS)

    def test_bad_tag(self):
        with self.assertRaises(ValueError):
            clientlua.gender_text(self.runtime(), CN_A, "other")

    def test_missing_functions_are_named(self):
        lua = lua54.LuaRuntime()
        lua.execute(BARE)
        with self.assertRaisesRegex(clientlua.ClientError, "applyGenderMultilanguage"):
            clientlua.gender_text(lua, CN_A, "male")
        lua = self.runtime()
        lua.execute("_T = nil")
        with self.assertRaisesRegex(clientlua.ClientError, "_T"):
            clientlua.gender_text(lua, CN_A, "male")

    def test_missing_language_table_is_named(self):
        with self.assertRaisesRegex(clientlua.ClientError, "language table"):
            with mock.patch("gamelab.names.load_table", return_value=None):
                clientlua.gender_selftest()


class HostedTest(unittest.TestCase):
    def test_open_text_runtime_translates_after_ignored(self):
        """names.ignored resets the reader, so open_text_runtime must install after it (needs the work folder)."""
        try:
            from gamelab.sim import host
            if lua54 is None or not host.available():
                self.skipTest("no engine host or game files")
        except ImportError:
            self.skipTest("no engine host")
        lua, ignored, counter = clientlua.open_text_runtime(langdb.parse(table()))
        self.assertEqual(lua.eval("T")("k", CN_A), EN_A)
        self.assertEqual(counter["hits"], 1)
        self.assertIsInstance(ignored, tuple)

    def test_gender_selftest_on_the_pack(self):
        """Every gendered dialogue row: the client's key equals ours for all, `_T` equals the table for 99%+."""
        try:
            from gamelab import names
            from gamelab.sim import host
            if lua54 is None or not host.available() or names.load_table() is None:
                self.skipTest("no engine host, game files or language table")
        except ImportError as e:
            self.skipTest(str(e))
        g = clientlua.gender_selftest()  # a client error is a failure, not a skip
        self.assertGreater(g["calls"], 0)
        self.assertEqual(g["key_same"], g["calls"])
        self.assertGreaterEqual(g["t_same"] * 100, g["calls"] * 99)
        self.assertEqual(g["t_same"] + sum(g["causes"].values()), g["calls"])
        for cause, n in g["causes"].items():  # texts are counted apart from calls (a text is two calls)
            self.assertLessEqual(len(g["cause_texts"][cause]), n, cause)


if __name__ == "__main__":
    unittest.main()
