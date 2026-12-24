"""gamelab.names on hand-built tables (invented strings, no game data); real-data checks skip without the pack."""
import tempfile
import unittest
from pathlib import Path

from gamelab import names
from gamelab.langdb import LangDbError, build, text_key
from gamelab.names import Text


def table(*pairs):
    from gamelab.langdb import parse
    return parse(build([(text_key(cn), en) for cn, en in pairs]))


T = table(("甲", "Quuxa"), ("乙", ""), ("丙", "Zed"), ("丁", "Wob"))


class Tr(unittest.TestCase):
    def test_empty_plain_and_type(self):
        t = Text(T)
        self.assertEqual(t.tr(None), ("", "empty"))
        self.assertEqual(t.tr(""), ("", "empty"))
        self.assertEqual(t.tr("Plain 12"), ("Plain 12", "plain"))
        with self.assertRaises(TypeError):
            t.tr(5)
        with self.assertRaises(TypeError):
            t.tr(b"x")

    def test_exact_and_empty_english(self):
        t = Text(T)
        self.assertEqual(t.tr("甲"), ("Quuxa", "en"))
        self.assertEqual(t.tr("乙")[1], "miss")  # in the table, English empty
        self.assertEqual(t.tr("戊")[1], "miss")

    def test_ignore_list_before_exact(self):
        self.assertEqual(Text(T, ("甲",)).tr("甲"), ("甲", "placeholder"))

    def test_kana_and_hangul_are_source_text(self):
        t = Text(T)
        for ch in ("あ", "ア", "ｱ", "가", "ᄀ", "ㄱ", "、"):
            self.assertEqual(t.tr(ch)[1], "miss", ch)
            self.assertEqual(t.en(ch, "?"), "?", ch)
        self.assertEqual(t.en("ab"), "ab")
        self.assertEqual(Text(table(("甲", "x가y"))).en("甲", "?"), "?")  # English holding hangul

    def test_ignore_list_is_substring(self):
        t = Text(T, ("戊己",))
        self.assertEqual(t.tr("x戊己y")[1], "placeholder")
        self.assertEqual(t.tr("戊")[1], "miss")
        self.assertEqual(t.tr("x戊己y"), ("x戊己y", "placeholder"))

    def test_split(self):
        t = Text(T)
        self.assertEqual(t.tr("甲;丙"), ("Quuxa;Zed", "split"))
        self.assertEqual(t.tr("甲;ab;丁"), ("Quuxa;ab;Wob", "split"))  # non-Han part kept
        self.assertEqual(t.tr("甲;戊")[1], "miss")  # one missing part
        self.assertEqual(t.tr("甲;乙")[1], "miss")  # empty English counts as missing

    def test_no_table(self):
        t = Text(None)
        self.assertEqual(t.tr("甲")[1], "miss")
        self.assertEqual(t.tr("甲;丙")[1], "miss")
        self.assertEqual(t.tr("abc")[1], "plain")

    def test_en_never_holds_han(self):
        t = Text(table(("甲", "has 乙 inside")), ("戊",))
        self.assertEqual(t.en("甲", "?"), "?")  # the English row itself holds Han
        self.assertEqual(t.en("戊x", "?"), "?")
        self.assertEqual(t.en("己", "?"), "?")
        self.assertEqual(t.en("己"), "")
        self.assertEqual(Text(T).en("甲"), "Quuxa")
        self.assertEqual(Text(T).en(None, "z"), "z")
        self.assertEqual(Text(T).en("abc", "z"), "abc")


def runtime(code):
    from lupa import lua54
    lua = lua54.LuaRuntime()
    lua.execute(code)
    return lua


class GenderKey(unittest.TestCase):
    """R4: the three forms of the client's rewrite, on invented text."""

    def test_form_1_rewrites_every_token_and_appends_nothing(self):
        got = names.gender_key("甲<key:keyGenderA>乙<key:keyGenderB_2>", "female")
        self.assertEqual(got, "甲<key:femaleA>乙<key:femaleB_2>")
        self.assertEqual(names.gender_key("<key:keyGender>", "male"), "<key:male>")

    def test_form_2_only_at_the_very_end(self):
        self.assertEqual(names.gender_key("甲<key:dialog12_a>", "male"), "甲<key:male_dialog12_a>")
        # in the middle: form 3
        self.assertEqual(names.gender_key("甲<key:dialog12>乙", "male"), "甲<key:dialog12>乙<key:male>")
        # trailing newline is not the end
        self.assertEqual(names.gender_key("甲<key:dialog1>\n", "male"), "甲<key:dialog1>\n<key:male>")

    def test_form_3_appends(self):
        self.assertEqual(names.gender_key("甲乙", "female"), "甲乙<key:female>")

    def test_form_1_wins_over_a_trailing_dialog_key(self):
        got = names.gender_key("<key:keyGenderX>甲<key:dialog3>", "male")
        self.assertEqual(got, "<key:maleX>甲<key:dialog3>")

    def test_append_only_rule_of_item_story(self):
        # `GetStoryContent` appends the key and rewrites nothing: a trailing dialog key and a keyGender token stay
        self.assertEqual(names.gender_key("甲<key:dialog3>", "male", rewrite=False), "甲<key:dialog3><key:male>")
        self.assertEqual(names.gender_key("甲<key:keyGenderA>", "female", rewrite=False), "甲<key:keyGenderA><key:female>")
        self.assertEqual(names.gender_key("甲<key:dialog3>", "male"), "甲<key:male_dialog3>")
        t = table(("甲<key:dialog3><key:male>", "Item"), ("甲<key:male_dialog3>", "Rewritten"))
        self.assertEqual(Text(t).tr("甲<key:dialog3>", "male", rewrite=False), ("Item", "en"))
        self.assertEqual(Text(t).tr("甲<key:dialog3>", "male"), ("Rewritten", "en"))

    def test_bad_tag_and_types_and_empty(self):
        for tag in ("Male", "", None, "none"):
            with self.assertRaises(ValueError):
                names.gender_key("甲", tag)
        with self.assertRaises(ValueError):
            names.gender_key("", "other")
        with self.assertRaises(TypeError):
            names.gender_key(5, "male")
        self.assertEqual(names.gender_key(None, "male"), "")
        self.assertEqual(names.gender_key("", "female"), "")


class TrGender(unittest.TestCase):
    G = table(("甲<key:male>", "Him"), ("甲<key:female>", "Her"), ("乙", "Plain only"), ("丙;丁", "Whole"),
              ("丙<key:male>;丁<key:male>", "no split"))

    def test_gender_hit_and_miss(self):
        t = Text(self.G)
        self.assertEqual(t.tr("甲", "male"), ("Him", "en"))
        self.assertEqual(t.tr("甲", "female"), ("Her", "en"))
        self.assertEqual(t.tr("甲")[1], "miss")  # no gender: the plain rules, which hold no such key

    def test_no_plain_fallback_and_no_split(self):
        t = Text(self.G)
        self.assertEqual(t.tr("乙", "male"), ("乙", "miss"))  # plain key exists, the client does not try it
        self.assertEqual(t.tr("乙")[1], "en")
        self.assertEqual(t.tr("丙;丁", "male"), ("丙;丁", "miss"))  # no `;` split
        self.assertEqual(t.tr("丙;丁")[1], "en")

    def test_empty_plain_placeholder_order_and_errors(self):
        t = Text(self.G, ignored=("甲",))
        self.assertEqual(t.tr(None, "male"), ("", "empty"))
        self.assertEqual(t.tr("", "female"), ("", "empty"))
        self.assertEqual(t.tr("Plain 1", "male"), ("Plain 1", "plain"))
        self.assertEqual(t.tr("甲", "male"), ("甲", "placeholder"))  # the ignore list comes before the key
        with self.assertRaises(TypeError):
            t.tr(5, "male")
        with self.assertRaises(ValueError):
            t.tr("甲", "other")
        with self.assertRaises(ValueError):
            t.tr("", "")

    def test_no_table(self):
        self.assertEqual(Text(None).tr("甲", "male"), ("甲", "miss"))


class Ignored(unittest.TestCase):
    def setUp(self):
        try:
            import lupa  # noqa: F401
        except ImportError:
            self.skipTest("lupa not installed")

    def test_absent_set_language_db(self):
        self.assertEqual(names.ignored(runtime("ed = {}")), ())

    def test_nothing_captured(self):
        lua = runtime("ed = {setLanguageDb = function() end}")
        self.assertEqual(names.ignored(lua), ())

    def test_capture_and_restore(self):
        lua = runtime("""
          calls = 0
          function use() return false end
          function setter() end
          ed = {isUseNativeConfig = use}
          CommonUtils = {SetLanguageLocalizationIgnored = setter}
          ed.setLanguageDb = function(name)
            assert(name == 'LanguageDbEN')
            if ed.isUseNativeConfig() then CommonUtils.SetLanguageLocalizationIgnored({'a', 'b', 'c'}) end
          end""")
        self.assertEqual(names.ignored(lua), ("a", "b", "c"))
        self.assertTrue(lua.eval("ed.isUseNativeConfig == use and CommonUtils.SetLanguageLocalizationIgnored == setter"))

    def test_restored_when_call_raises(self):
        lua = runtime("""
          function use() return false end
          function setter() end
          ed = {isUseNativeConfig = use, setLanguageDb = function() error('boom') end}
          CommonUtils = {SetLanguageLocalizationIgnored = setter}""")
        self.assertEqual(names.ignored(lua), ())
        self.assertTrue(lua.eval("ed.isUseNativeConfig == use and CommonUtils.SetLanguageLocalizationIgnored == setter"))

    def test_common_utils_absent_is_restored_to_nil(self):
        lua = runtime("""ed = {setLanguageDb = function() if CommonUtils then CommonUtils.SetLanguageLocalizationIgnored({'q'}) end end}""")
        self.assertEqual(names.ignored(lua), ("q",))
        self.assertIsNone(lua.eval("CommonUtils"))
        self.assertIsNone(lua.eval("ed.isUseNativeConfig"))


class ConfigStrings(unittest.TestCase):
    def setUp(self):
        try:
            import lupa  # noqa: F401
        except ImportError:
            self.skipTest("lupa not installed")

    FAKE = """
      local tables = {Thing = {[1] = {Name = 'x', Tags = {'p', 'q'}, N = 3}, [2] = {Name = 'y'}}, Empty = {}}
      tables['Skill/Skill_1'] = {[7] = {Text = 'z'}}
      ed = {ConfigMgr = {LoadConfigFile = function(self, n) if not tables[n] then error('no ' .. n) end end},
            getDataTable = function(n) return tables[n] end}"""

    def test_walk_and_field(self):
        lua = runtime(self.FAKE)
        self.assertEqual(names.config_strings(lua, "Thing"),
                         [("Name", "x"), ("Name", "y"), ("Tags", "p"), ("Tags", "q")])
        self.assertEqual(names.config_strings(lua, "Skill/Skill_1"), [("Text", "z")])

    def test_unloadable_raises(self):
        lua = runtime(self.FAKE)
        with self.assertRaises(LookupError):
            names.config_strings(lua, "Nope")
        with self.assertRaises(LookupError):
            names.config_strings(lua, "Empty")

    def test_depth_limit(self):
        lua = runtime(self.FAKE + """
          local deep = {s = 'top'}
          local cur = deep
          for i = 1, 12 do cur.n = {} cur = cur.n end
          cur.s = 'bottom'
          tables.Deep = {deep}""")
        self.assertEqual(names.config_strings(lua, "Deep"), [("s", "top")])


class Files(unittest.TestCase):
    def test_load_table(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "L.bytes"
            self.assertIsNone(names.load_table(p))
            p.write_bytes(build([(text_key("甲"), "Quuxa")]))
            self.assertEqual(names.load_table(p), {text_key("甲"): "Quuxa"})
            p.write_bytes(b"\x01" + p.read_bytes()[1:])
            with self.assertRaises(LangDbError):
                names.load_table(p)

    def test_lang_path_prefers_work_folder(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / names.LANG_FILE
            f.parent.mkdir(parents=True)
            f.write_bytes(b"")
            self.assertEqual(names.lang_path(d), f)


class RealData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from gamelab.sim import host
            if not host.available():
                raise unittest.SkipTest("hosted engine data not in the work folder")
            cls.table = names.load_table()
            if cls.table is None:
                raise unittest.SkipTest("no language table in the work folder")
            cls.lua = host.new_runtime()
            host.load(cls.lua)
        except ImportError:
            raise unittest.SkipTest("lupa not installed")

    def test_ignore_list_not_empty(self):
        self.assertTrue(names.ignored(self.lua))

    def test_no_miss_in_names(self):
        t = Text(self.table, names.ignored(self.lua))
        for cfg in ("Unit", "Fairy"):
            rows = [s for f, s in names.config_strings(self.lua, cfg) if f == "DisplayName"]
            self.assertTrue(rows)
            self.assertEqual([s for s in rows if t.tr(s)[1] == "miss"], [], cfg)


if __name__ == "__main__":
    unittest.main()
