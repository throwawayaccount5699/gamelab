"""gamelab.web.skills on a hand-written Lua `ed` (invented heroes, skills and text). No game files; the Lua cases skip
without lupa."""
import unittest
from unittest import mock

from gamelab import names
from gamelab.langdb import text_key
from gamelab.web import clientlua, richtext, skills

try:
    from lupa import lua54
except ImportError:  # pragma: no cover
    lua54 = None

# Skills of hero 7: 1 and 2 show, 3 is hidden by IsShow, 4 has no DisplayName and a text the table lacks. The formatter
# raises when `isClientInEp` is not set (the real one does), and with a small server time it returns one fallback
# sentence. Hero 8 has no season row. Season 101 is the one `UnitSeasonSkill` key.
ED = """
LOGS = {}
PB_ENUMS = {['.enumx.SeasonType'] = {by = {SeasonType_Mn = 1}}}
function T(k, s) return TABLE[s] or s end
TABLE = {['描述甲'] = 'Hits for {N}', ['名甲'] = 'Alpha', ['简甲'] = 'short'}
ed = {ConfigMgr = {LoadConfigFile = function() end}, HeroModel = {}, HeroUtils = {}}
local base = {
  {SkillID = 11, Slot = 1, DisplaySlot = 1, SkillLevel = 1, SkillType = 'manual', CD = 3, UnlockLevel = 1,
   UnlockExclusive = -1, UnlockMastery = -1, UnlockAwakenLevel = 0, UnlockSeasonLevel = 0, UnlockByImba = false,
   DisplayName = '名甲', SimpleDescription = '简甲', Description = '描述甲', IsShow = true},
  {SkillID = 21, Slot = 2, DisplaySlot = 5, SkillLevel = 2, UnlockLevel = 10, DisplayName = '名甲',
   Description = '描述甲;乙', IsShow = true},
  {SkillID = 31, SkillLevel = 3, IsShow = false, Description = '描述甲'},
  {SkillID = 41, Slot = 4, DisplaySlot = 4, SkillLevel = 4, Description = '描述丙', IsShow = true},
}
local season = {{SkillID = 91, Slot = 7, DisplaySlot = 7, SkillLevel = 1, DisplayName = '名甲', Description = '描述甲', IsShow = true}}
function ed.HeroUtils.GetHeroAllDisplaySkills(tid, ep)
  local out = {}
  if tid == 7 then for _, r in ipairs(ep and season or base) do if r.IsShow then out[#out + 1] = r end end end
  return out
end
SMALL_TIME = false
function ed.HeroModel.GetFormattingSkillDescription(tid, id, color)
  local in_ep = ed.isClientInEp()
  if SMALL_TIME then return 'fallback sentence' end
  for _, r in ipairs(base) do if r.SkillID == id then
    local t = T('k', r.Description)
    return t .. (in_ep and ' [EP ' .. ed.getClientSeasonType() .. ']' or ' [MN]') .. ' ' .. color
  end end
  return ''
end
function ed.formatSkillDescription(text, row, color, enh) return text .. ' <season ' .. ed.getClientSeasonType() .. '>' end
local kw = {alpha = {Keyword = 'alpha', DisplayTips = '描述甲', DisplayPic = 'a.png'}, pic = {Keyword = 'pic', DisplayPic = 'p.png'},
  bare = {Keyword = 'bare'}, emptypic = {Keyword = 'emptypic', DisplayPic = ''}, emptytip = {Keyword = 'emptytip', DisplayTips = ''},
  placeholder = {Keyword = 'placeholder', DisplayTips = '无译文'}}
local attr = {ATK = {Name = 'ATK', SkillDesTips = '名甲'}}
local hyper = {rule = {Type = 'Rule', Content = '简甲'}, other = {Type = 'Other', Content = 'x'}}
function ed.getDataTable(n)
  if n == 'SkillKeywords' then return kw end
  if n == 'UnitSeasonSkill' then return {[101] = {[7] = {CasterID = 1}}} end
  if n == 'Stage' then return {{SeasonType = 3}, {SeasonType = 108}, {}} end
  return {}
end
function ed.lookupDataTable(t, f, k)
  local tb = ({SkillKeywords = kw, UnitAttr = attr, HyperLink = hyper})[t]
  local r = tb and tb[k]
  if r == nil then return nil end
  if f then return r[f] end
  return r
end
"""

TABLE = {text_key("描述甲"): "Hits for {N}", text_key("名甲"): "Alpha", text_key("简甲"): "short"}


def bare():
    lua = lua54.LuaRuntime()
    lua.execute(ED)
    return lua


def new_text():
    return names.Text(TABLE, ())


class Counting:
    """Wraps `clientlua.call` and counts the calls."""

    def __init__(self):
        self.n = 0
        self.real = clientlua.call

    def __call__(self, *a, **k):
        self.n += 1
        return self.real(*a, **k)


@unittest.skipIf(lua54 is None, "lupa not installed")
class LuaTest(unittest.TestCase):
    def test_hero_skills_rows_and_variants(self):
        lua = bare()
        with mock.patch.object(clientlua, "call", Counting()) as c:
            rows = skills.hero_skills(lua, new_text(), 7, 108)
        self.assertGreater(c.n, 0)  # every call into the client goes through clientlua.call
        self.assertEqual([r["SkillID"] for r in rows], [11, 21, 41])  # IsShow only
        a = rows[0]
        self.assertEqual((a["Slot"], a["DisplaySlot"], a["SkillType"], a["CD"], a["UnlockByImba"]),
                         (1, 1, "manual", 3, False))
        self.assertEqual(a["name"]["en"], "Alpha")
        self.assertEqual(a["simple"]["en"], "short")
        self.assertEqual(a["mn"], {"src": "描述甲", "en": "Hits for {N} [MN] FFFFFF", "status": "en"})
        self.assertEqual(a["ep"]["en"], "Hits for {N} [EP 108] FFFFFF")
        self.assertIsNone(rows[1]["SkillType"])  # a missing value is None
        self.assertEqual(rows[1]["UnlockExclusive"], None)

    def test_no_display_name_is_empty(self):
        rows = skills.hero_skills(bare(), new_text(), 7, 108)
        self.assertEqual(rows[2]["name"], {"src": "", "en": "", "status": "empty"})

    def test_split_and_untranslated_texts_are_miss(self):
        rows = skills.hero_skills(bare(), new_text(), 7, 108)
        # row 21: `;` list whose second part is not in the table; the client's T returns the source, which holds CJK
        self.assertEqual(rows[1]["mn"]["status"], "miss")
        self.assertEqual(rows[2]["mn"]["status"], "miss")
        # a split text must not show T's output even when every part translates
        t = names.Text({**TABLE, text_key("乙"): "Beta"}, ())
        self.assertEqual(t.tr("描述甲;乙")[1], "split")
        rows = skills.hero_skills(bare(), t, 7, 108)
        self.assertEqual(rows[1]["mn"]["status"], "miss")
        self.assertTrue(names.CJK.search(rows[1]["mn"]["en"]))

    def test_formatted_helper(self):
        t = new_text()
        self.assertEqual(skills.formatted(t, "", "x")["status"], "empty")
        self.assertEqual(skills.formatted(t, "plain text", "plain text")["status"], "plain")
        self.assertEqual(skills.formatted(t, "描述甲", "")["status"], "miss")

    def test_without_set_env_the_formatter_raises(self):
        lua = bare()
        with self.assertRaises(clientlua.ClientError):
            clientlua.call(lua, lua.eval("ed.HeroModel.GetFormattingSkillDescription"), 7, 11, "FFFFFF")

    def test_fallback_sentence_is_caught(self):
        lua = bare()
        lua.execute("SMALL_TIME = true")
        rows = skills.hero_skills(lua, new_text(), 7, 108)
        self.assertTrue(skills.fallback([r["mn"]["en"] for r in rows]))
        self.assertTrue(skills.fallback([r["ep"]["en"] for r in rows]))
        rows = skills.hero_skills(bare(), new_text(), 7, 108)
        self.assertFalse(skills.fallback([r["mn"]["en"] for r in rows]))

    def test_fallback_rule(self):
        self.assertFalse(skills.fallback([]))
        self.assertFalse(skills.fallback(["a"]))
        self.assertTrue(skills.fallback(["a", "a"]))
        self.assertFalse(skills.fallback(["a", "a", "b", "c"]))  # exactly half
        self.assertFalse(skills.fallback([str(i) for i in range(12)] + ["0"]))  # 13 texts, one repeated pair
        self.assertTrue(skills.fallback(["x"] * 22))

    def test_season_skills(self):
        lua = bare()
        self.assertEqual(skills.season_keys(lua), [101])
        out = skills.season_skills(lua, new_text(), 7, [101])
        self.assertEqual(list(out), [101])
        r = out[101][0]
        self.assertEqual((r["SkillID"], r["DisplaySlot"]), (91, 7))
        self.assertEqual(r["text"]["en"], "Hits for {N} <season 101>")
        self.assertEqual(skills.season_skills(lua, new_text(), 8, [101]), {})  # no season row

    def test_pack_season(self):
        self.assertEqual(skills.pack_season(bare()), 108)

    def test_glossary_order_and_kinds(self):
        lua = bare()
        keys = ["alpha", "ATK", "rule", "other", "nowhere", "pic", "bare", "emptypic", "emptytip", "placeholder"]
        g = skills.glossary(lua, new_text(), keys)
        self.assertEqual((g["alpha"]["kind"], g["alpha"]["table"], g["alpha"]["pic"]),
                         ("tip", "SkillKeywords.DisplayTips", "a.png"))  # tip and picture: tip, pic kept
        self.assertEqual(g["alpha"]["en"], "Hits for {N}")
        self.assertEqual((g["ATK"]["kind"], g["ATK"]["table"]), ("tip", "UnitAttr.SkillDesTips"))
        self.assertEqual((g["rule"]["kind"], g["rule"]["table"]), ("tip", "HyperLink.Content"))
        self.assertEqual((g["pic"]["kind"], g["pic"]["table"], g["pic"]["pic"], g["pic"]["status"]),
                         ("picture", None, "p.png", "empty"))
        for k in ("bare", "nowhere", "other"):  # neither; no table; a HyperLink row of another Type
            self.assertEqual((g[k]["kind"], g[k]["pic"]), ("none", None), k)
        self.assertEqual((g["emptypic"]["kind"], g["emptypic"]["pic"]), ("none", None))  # "" is not a picture
        self.assertEqual((g["emptytip"]["kind"], g["emptytip"]["status"]), ("tip", "empty"))  # "" is a tip
        self.assertEqual((g["placeholder"]["kind"], g["placeholder"]["status"]), ("tip", "miss"))
        self.assertEqual(set(g), set(keys))
        self.assertNotIn("DisplayContent", skills._RESOLVE)

    def test_glossary_holds_every_keyword_row(self):
        self.assertEqual(set(skills.glossary(bare(), new_text(), [])),
                         {"alpha", "pic", "bare", "emptypic", "emptytip", "placeholder"})

    def test_per_hero_fallback_counts_only_that_hero(self):
        good = skills.hero_skills(bare(), new_text(), 7, 108)
        lua = bare()
        lua.execute("SMALL_TIME = true")
        bad = skills.hero_skills(lua, new_text(), 7, 108)
        fell = [fallback_hero for fallback_hero, rows in ((1, good), (2, bad), (3, good))
                if skills.fallback([r["mn"]["en"] for r in rows]) or skills.fallback([r["ep"]["en"] for r in rows])]
        self.assertEqual(fell, [2])


def srow(mn, ep=None, name="n"):
    t = lambda en, status="en": {"en": en, "status": status}  # noqa: E731
    return {"name": t(name), "simple": t("s"), "mn": mn, "ep": ep or mn}


def stext(en, status="en"):
    return {"en": en, "status": status}


def gentry(kind="tip", en="tip", status="en"):
    if kind != "tip":
        en, status = "", "empty"
    return {"kind": kind, "table": "t" if kind == "tip" else None, "pic": "p" if kind == "picture" else None, "en": en,
            "status": status}


class SummarizeTest(unittest.TestCase):
    """`summarize` and `count()`: the check line and the exit code."""

    def docs(self, text, n=3):
        return {i: {"skills": [srow(stext(f"{text} {i} {j}")) for j in range(n)], "season": {}} for i in (1, 2)}

    def test_a_clean_pack_passes(self):
        line, details, ok = skills.summarize(self.docs("a <link=K>k</link>"), {"K": gentry()}, 2)
        self.assertTrue(ok, details)
        self.assertIn("links: 1 of 1 keys resolve as the client's popup does (tip text 1, picture only 0, tip not translated 0)",
                      line)

    def test_tip_not_translated_is_counted_and_does_not_fail(self):
        for status in ("miss", "placeholder"):
            gl = {"K": gentry(en="中文", status=status), "P": gentry("picture")}
            line, details, ok = skills.summarize(self.docs("a <link=K>k</link> <link=P>p</link>"), gl, 2)
            self.assertIn("(tip text 0, picture only 1, tip not translated 1)", line)
            self.assertIn("links: 2 of 2 keys resolve", line)
            self.assertTrue(ok, details)

    def test_a_link_with_nothing_to_show_fails_and_is_listed(self):
        gl = {"P": gentry("picture")}
        docs = self.docs("x")
        docs[1]["skills"][0] = srow(stext('<link=P><sprite name="s"></link>'))
        line, details, ok = skills.summarize(docs, gl, 2)
        self.assertFalse(ok)
        self.assertEqual(details, ["  link with nothing to show: P"])
        self.assertIn("links: 1 of 1 keys resolve", line)  # it resolves; it is the link that has nothing to show

    def test_other_failures(self):
        gl = {"K": gentry()}
        docs = self.docs("a <link=K>k</link>")
        self.assertFalse(skills.summarize(docs, gl, 3)[2])  # a hero of the pack has no document
        docs[1]["skills"][0] = srow(stext("a<blink>b</blink>"))
        line, _, ok = skills.summarize(docs, gl, 2)
        self.assertFalse(ok)
        self.assertIn("markup: 2 unknown tags", line)  # the `mn` and the `ep` text
        docs = self.docs("a <link=Z>z</link>")
        line, details, ok = skills.summarize(docs, gl, 2)
        self.assertFalse(ok)
        self.assertEqual(details[0], "  link key with no tip and no picture: Z")
        docs = self.docs("x")
        docs[2]["skills"] = [srow(stext("one")) for _ in range(4)]
        line, details, ok = skills.summarize(docs, gl, 2)
        self.assertFalse(ok)
        self.assertIn("fallback text 1 of 2 heroes", line)
        self.assertEqual(details, ["  fallback text: hero 2 (the server inputs are missing?)"])

    def run_count(self, docs_text, gl):
        """`count()` over fakes: every hero gets two rows whose text is `docs_text`; the glossary is `gl`."""
        import io
        from contextlib import redirect_stdout
        out = io.StringIO()
        hs = [{"id": 1}, {"id": 2}]
        rows = lambda lua, text, tid, season: [{**srow(stext(docs_text.format(tid, j))), "SkillID": j}  # noqa: E731
                                                for j in range(2)]
        with mock.patch.object(names, "load_table", return_value={}), \
                mock.patch.object(clientlua, "open_text_runtime", return_value=(object(), (), None)), \
                mock.patch.object(skills.heroes, "hero_rows", return_value=hs), \
                mock.patch.object(skills, "pack_season", return_value=108), \
                mock.patch.object(skills, "season_keys", return_value=[101]), \
                mock.patch.object(skills, "hero_skills", side_effect=rows), \
                mock.patch.object(skills, "season_skills", return_value={}), \
                mock.patch.object(skills, "glossary", side_effect=lambda lua, text, keys: {k: gl[k] for k in keys}), \
                redirect_stdout(out):
            code = skills.count()
        return code, out.getvalue()

    def test_count_exits_0_on_a_clean_pack(self):
        code, out = self.run_count("a {} {} <link=K>k</link>", {"K": gentry()})
        self.assertEqual(code, 0, out)
        self.assertIn("links: 1 of 1 keys resolve", out)

    def test_count_exits_1_when_a_link_has_nothing_to_show(self):
        code, out = self.run_count('a {} {} <link=P><sprite name="s"></link>', {"P": gentry("picture")})
        self.assertEqual(code, 1)
        self.assertIn("  link with nothing to show: P", out)

    def test_count_reaches_tip_not_translated(self):
        code, out = self.run_count("a {} {} <link=K>k</link>", {"K": gentry(en="中文", status="miss")})
        self.assertEqual(code, 0, out)
        self.assertIn("tip not translated 1)", out)


class PureTest(unittest.TestCase):
    def test_link_keys(self):
        t = ['a <link=X1>b</link> <link=Y>', "<link=X1>", None, "<link=>"]
        self.assertEqual(skills.link_keys(t), ["", "X1", "Y"])

    def test_link_words(self):
        t = ["<link=A>the <u>rear</u></link> <link=A>rear</link> <link=A>rear</link>", "<link=N>150%</link> <link=E></link> <link=B>b</link><link=B>a</link>", None]
        self.assertEqual(skills.link_words(t), {"A": "rear", "B": "a"})

    def test_markup_stats(self):
        unknown, bad_link, bare_sprite = skills.markup_stats(
            ['<style=highlight><link=A>x</link></style><zz>y</zz>', '<link=Z>q</link><sprite name="s">'], {"A": "a"})
        self.assertEqual((unknown, bad_link, bare_sprite), (1, 1, 1))

    def test_picture_links(self):
        labels = {"P": ""}  # a picture key: in the glossary, with an empty label
        h, s = richtext.to_nodes("<link=P>shown</link>", labels)
        self.assertEqual((h, s["unknown_link"]), ([{"kind": "link", "key": "P", "nodes": ["shown"]}], 0))
        self.assertEqual(skills.empty_links(["<link=P>shown</link>"], labels), [])
        self.assertEqual(skills.empty_links(['<link=P><sprite name="s"></link>'], labels), ["P"])  # fails
        self.assertEqual(skills.empty_links(['<link=T><sprite name="s"></link>'], {"T": "Tip"}), [])  # label shown

    def test_pipe_key_is_unknown_link(self):
        h, s = richtext.to_nodes("<link=A|1>x</link>", {"A|1": "a", "A": "a"})
        self.assertEqual((h, s["unknown_link"]), (["x"], 1))


if __name__ == "__main__":
    unittest.main()
