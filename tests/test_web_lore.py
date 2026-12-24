"""gamelab.web.lore on a hand-written client (invented strings and ids, a table from langdb.build). The real-pack
test skips without the work folder. No game text anywhere."""
import unittest

from gamelab import langdb, names
from gamelab.web import clientlua, lore

try:
    from lupa import lua54
except ImportError:  # pragma: no cover
    lua54 = None

A, G, P, M, E_ = "甲乙", "丙丁", "戊己", "庚辛", "壬癸"  # plain-hit, gendered, placeholder, miss, empty-english source

PAIRS = [(A, "Alpha"), (G + "<key:male>", "He says"), (G + "<key:female>", "She says"),
         ("序" + "<key:male>", "Ch he"), ("序" + "<key:female>", "Ch she"), ("章<key:male>", "Chapter"), ("章<key:female>", "Chapter"), ("行", "Line"),
         ("事", "Story one"), ("选", "Pick"),
         ("故<key:male>", "Tale he"), ("故<key:female>", "Tale she"), ("题", "Title <b>x</b>"), ("文", "Page text"),
         ("故<key:dialog3><key:male>", "Item he"), ("故<key:dialog3><key:female>", "Item she"),
         ("故<key:male_dialog3>", "WRONG rewrite"), ("文<male>m</male><female>f</female>", "Page <male>he</male><female>she</female>"), ("组", "Group"), ("区", "Zone"), ("物", "Thing"), ("案", "Case name")]

# A client of the real shape, small: configs are plain Lua tables, the client functions read them.
WORLD = """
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
enum = {AvatarGender = {Male = 1, Female = 2, None = 0}, GenderLocal = {Avatar = 5}}
function _T(key) return T('k', key) end
local tags = {[1] = 'male', [2] = 'female'}
ed.applyGenderMultilanguage = function(s, g, kind)
  local tag = tags[g]
  return s .. '<key:' .. tag .. '>'
end
-- the avatar wrappers read the avatar model, which a host lacks: using one is a failure
ed.applyLocalAvatarMultiLanguageKey = function() error('avatar wrapper used') end
ed.getTaskLineName = ed.applyLocalAvatarMultiLanguageKey
ed.ConfigMgr = {LoadConfigFile = function() end}
CFG = {}
ed.getDataTable = function(name) return CFG[name] end
ed.TaskExplEnum = {Line = 'ExplLine', Step = 'ExplStep'}
ed.lookupExplDataTable = function(t, idx, id)
  local f = CFG[t .. 'File']
  return f and f[id]
end
ed.TaskModel = {GetChapterIdByLineId = function(self, id) return id // 10000 end}
PLOTS_OF = {}
ed.TaskHistoryDialogueTaskStepCell = {GetPlotInfoList = function(self, line, task, step)
  return PLOTS_OF[line .. ':' .. task .. ':' .. step] or {}
end}
local NC = {}
ed.NCDialogueBase = NC
NC.GetDialogueTextConfig = function(self, id) return CFG.TextRows[id] end
NC.GetDialogueChoiceConfig = function(self, id) return CFG.ChoiceRows[id] end
NC.HandleGenderRichText = function(self, s)
  local male = self:GetAvatarGender() == 1
  local drop, keep = male and 'female' or 'male', male and 'male' or 'female'
  s = s:gsub('<' .. drop .. '>.-</' .. drop .. '>', '')
  return (s:gsub('</?' .. keep .. '>', ''))
end
ed.lookupDataTable = function(name, idx, id) local t = CFG[name]; return t and t[id] end
ed.TrustUtils = {GetStoryConfig = function(hero) return CFG.TrustStory[hero] end,
                 GetStoryUnlockTrustNeed = function(hero, i) return i == 2 and 30 or 0 end}
ed.GalleryUtils = {GetTextDesConfig = function(id) return CFG.TextDes[id] end}
"""

CONFIG = """
CFG.Chapter = {[5501] = {ChapterName = '章', ChapterOrder = '', ChapterText = '序', Gender = true, ChapterTip = ''}}
CFG.ExplTaskAll = {ExplLine = {[55010100] = '_1', [55010200] = '_1', bad = '_1'}, ExplStep = {[55010100] = '_1'}}
CFG.ExplLineFile = {[55010100] = {LineName = '行', LineType = 1}, [55010200] = {LineName = 'zz', LineType = 2}}
CFG.ExplStepFile = {[55010100] = {[1] = {[1] = {Story = '事', Detail = ''},
                                         [2] = {Story = '', Detail = ''}},
                                  [2] = {[1] = {Story = '丙丁', Detail = '', Gender = true}}}}
PLOTS_OF['55010100:1:1'] = {{plotID = 11111, plotType = 'Normal', timelineDes = ''}, {plotID = 22222, plotType = 'Timeline', timelineDes = '案'}}
PLOTS_OF['55010100:1:2'] = {{plotID = 11111, plotType = 'Normal', timelineDes = ''}}
CFG.DialogueTextIndex = {DialogueText = {[1111101] = 'a', [1111102] = 'a', [3333301] = 'a', [3333303] = 'a'},
                         DialogueChoice = {[5] = 'a'}}
CFG.TextRows = {
  [1111101] = {Text = '甲乙', Gender = false, SpeakerName = '甲乙', ChoiceID = 0, DGender = false},
  [1111102] = {Text = '丙丁', Gender = true, SpeakerName = '', ChoiceID = 5, DGender = true},
  [3333301] = {Text = '', Gender = false, SpeakerName = '', ChoiceID = 0},
  [3333303] = {Text = 'plain 7', Gender = false, SpeakerName = '', ChoiceID = 0},
}
CFG['DialogueText/F1'] = {[1111101] = {}, [1111102] = {}, [3333301] = {}, [3333303] = {}, [9999901] = {}, [9999902] = {}}
CFG.ChoiceRows = {[5] = {{OptionText = '选', Gender = false, StatementId = {1, 2}, LastStatementId = 9, NextID = 3},
                         {OptionText = '丙丁', Gender = true, StatementId = {5, 3}},
                         {OptionText = '', Gender = false}}}
CFG['DialogueChoice/F1'] = {[5] = {{}, {}, {}}, [6] = {{}, {}}}
CFG.TrustStory = {[7] = {{StoryID = 1, Story = '故', Gender = true, IsDefaultUnlock = true},
                         {StoryID = 2, Story = '事', IsDefaultUnlock = false}}, [8] = {}}
CFG.UnitStory = {[7] = {{Content1 = '甲乙', Content2 = '', Content3 = '无'}}, [8] = {{Content1 = '无'}}}
CFG.GalleryStoryType = {Zq_a = {Name = '组', Order = 1, ZoneGroupID = 70001}, Zq_b = {Name = '无', Order = 2, ZoneGroupID = 99}}
CFG.ZoneGroup = {[70001] = {ZoneGroupName = '区'}}
CFG.GalleryTextDes = {[100] = {StoryType = 'Zq_a', Order = 1}, [200] = {StoryType = 'Zq_a', Order = 2},
                      [300] = {StoryType = 'Zq_a', Order = 3}}
CFG.TextDes = {[100] = {{Order = 2, Title = '', Content = '文<male>m</male><female>f</female>'}, {Order = 1, Title = '题', Content = '丙丁', Gender = true}},
               [200] = {{Order = 1, Title = '', Content = '文'}}, [999] = {{Order = 1, Title = '', Content = '文'}}}
CFG.GalleryItem = {[11] = {StoryType = 'Zq_a'}, [12] = {StoryType = 'Zq_a'}, [13] = {StoryType = 'Zq_a'}}
CFG.ItemStory = {[11] = {Content = '物'}, [13] = {Content = '故<key:dialog3>', Gender = true}}
CFG.GalleryCase = {[1] = {CaseName = '案', Text = '无'}}
CFG.PlotReview = {[22222] = {TimelineDes = '案'}}
CFG.Plot = {[11111] = {Res = 'a/b/tale_scene_11111.asset', Mode = 'Lite', SkipText = '甲乙'},
            [22222] = {Res = 'a/b/other_1.asset', Mode = 'Lite'}}
CFG.PlotIndex = {Plot = {[11111] = '_9901', [22222] = '_9902', [3333300] = '_1'}}
"""


@unittest.skipIf(lua54 is None, "lupa not installed")
class LoreTest(unittest.TestCase):
    def setUp(self):
        self.lua = lua54.LuaRuntime()
        self.lua.execute(WORLD)
        table = langdb.parse(langdb.build([(langdb.text_key(cn), en) for cn, en in PAIRS]))
        clientlua.install_text(self.lua, table)
        self.lua.execute(CONFIG)
        self.text = names.Text(table, ignored=("壬癸",))

    def read(self, fn):
        return fn(self.lua, self.text)

    def test_chapter_gendered_and_named(self):
        ch = self.read(lore.read_chapters)
        self.assertEqual(len(ch), 1)
        self.assertEqual(ch[0]["name"]["en"], "Chapter")
        self.assertEqual((ch[0]["text"]["en"], ch[0]["text"]["f"]), ("Ch he", "Ch she"))
        self.assertEqual(ch[0]["order"]["status"], "empty")

    def test_lines_steps_plots(self):
        lines = self.read(lore.read_lines)
        # the non-numeric id is skipped; a line with no ExplStep entry is kept with no steps
        self.assertEqual([ln["id"] for ln in lines], [55010100, 55010200])
        self.assertEqual([ln["chapter"] for ln in lines], [5501, 5501])
        self.assertEqual(lines[1]["steps"], [])
        self.assertEqual(lines[1]["name"]["status"], "plain")
        steps = lines[0]["steps"]
        self.assertEqual([(s["task"], s["step"]) for s in steps], [(1, 1), (1, 2), (2, 1)])
        # a step with no story text is kept
        self.assertEqual(steps[1]["story"]["status"], "empty")
        # a gendered step goes through the rewrite for both genders, never the avatar wrapper (which raises)
        self.assertEqual((steps[2]["story"]["en"], steps[2]["story"]["f"]), ("He says", "She says"))
        # a plot used by two steps appears under each
        self.assertEqual([[p["id"] for p in s["plots"]] for s in steps], [[11111, 22222], [11111], []])

    def test_dialogue_indexed_only_and_kinds(self):
        dlg = self.read(lore.read_dialogue)
        self.assertEqual([d["id"] for d in dlg], [1111101, 1111102, 3333301, 3333303])
        self.assertEqual([d["plot"] for d in dlg], [11111, 11111, 33333, 33333])
        self.assertEqual([d["text"]["status"] for d in dlg], ["en", "en", "empty", "plain"])
        self.assertEqual(dlg[1]["text"]["en"], "He says")
        self.assertEqual(dlg[1]["text"]["f"], "She says")
        self.assertTrue(dlg[1]["dgender"])
        self.assertEqual(dlg[1]["choice"], 5)

    def test_rows_in_no_index_are_counted_not_returned(self):
        self.assertEqual(lore.count_no_index(self.lua, ["DialogueText/F1"]), (6, 2))
        self.assertEqual(lore.count_no_index(self.lua, ["DialogueChoice/F1"]), (5, 2))
        ids = {d["id"] for d in self.read(lore.read_dialogue)}
        self.assertNotIn(9999901, ids)

    def test_choices_statements_and_empty(self):
        chs = self.read(lore.read_choices)
        self.assertEqual([c["i"] for c in chs], [1, 2, 3])
        self.assertEqual(chs[0]["statements"], [1, 2])
        self.assertEqual((chs[0]["last"], chs[0]["next"]), (9, 3))
        self.assertEqual(chs[1]["statements"], [5, 3])
        self.assertEqual(chs[1]["text"]["en"], "He says")
        self.assertTrue(chs[2]["empty"])

    def test_plot_heads(self):
        heads = lore.read_plots(self.lua, self.text, {11111, 22222, 99999})
        self.assertEqual(sorted(heads), [11111, 22222])  # no Plot row: left out
        self.assertEqual((heads[11111]["kind"], heads[11111]["file"]), ("tale_scene", "_9901"))
        self.assertEqual(heads[11111]["skip"]["en"], "Alpha")
        self.assertEqual(heads[22222]["skip"]["status"], "empty")

    def test_summary_lines_hold_counts_only(self):
        data = {"chapters": self.read(lore.read_chapters), "lines": self.read(lore.read_lines),
                "dialogue": self.read(lore.read_dialogue), "choices": self.read(lore.read_choices),
                "plot_index": lore.plot_index_ids(self.lua)}
        data["plots"] = {}
        out = lore.summarize(data)
        self.assertTrue(out[0].startswith("chapters: 1 of 1 named; story lines 2 of 2 in a chapter (named 1)"), out[0])
        self.assertIn("steps: 3; story text 2 of 2 in English; plot entries by the client's rule 3 (2 plots, 1 with"
                      " dialogue)", out[1])
        # empty and plain lines are left out of the denominator and reported on their own line
        self.assertIn("dialogue: 2 of 2 indexed lines in English for both genders (1 without the gender rule)", out[2])
        self.assertIn("empty 1, plain 1 (of 4 indexed lines)", out[3])
        self.assertEqual(out[4], "dialogue not in English: ")
        # plots: 11111 has lines 1, 2 (from 01); 33333 has lines 1, 3 (a gap)
        self.assertIn("order: 1 of 2 plots number their lines from 01; 2 of 4 rows in an indexed plot", out[5])
        self.assertIn("choice branches ascending 1 of 2", out[5])
        for line in out:  # counts only: none of the invented source or English text
            for word in ("Alpha", "He says", "Chapter", "甲"):
                self.assertNotIn(word, line)

    def test_hero_stories_gendered_and_empty_list(self):
        got = lore.read_hero_stories(self.lua, self.text, [7, 8, 9])
        self.assertEqual(sorted(got), [7, 8, 9])
        self.assertEqual([s["id"] for s in got[7]], [1, 2])
        self.assertEqual((got[7][0]["story"]["en"], got[7][0]["story"]["f"]), ("Tale he", "Tale she"))
        self.assertTrue(got[7][0]["default"])
        self.assertEqual([s["trust"] for s in got[7]], [0, 30])  # the TrustReward row's Trust, 0 when none
        self.assertEqual(got[7][1]["story"]["en"], "Story one")
        self.assertEqual(got[8], [])  # a row that is empty
        self.assertEqual(got[9], [])  # a hero with no row
        self.assertEqual(sorted(lore.read_hero_stories(self.lua, self.text)), [7, 8])

    def test_long_story_counts_heroes_with_english(self):
        got = lore.read_long_story(self.lua, self.text)
        self.assertEqual({k: len(v) for k, v in got.items()}, {7: 2, 8: 1})  # empty strings are no text
        self.assertEqual([t["status"] for t in got[7]], ["en", "miss"])

    def test_archive(self):
        a = lore.read_archive(self.lua, self.text)
        self.assertEqual([(g["name"]["status"], g["zone_name"] and g["zone_name"]["en"]) for g in a["groups"]],
                         [("en", "Zone"), ("miss", None)])
        t = {x["id"]: x for x in a["texts"]}
        self.assertEqual(sorted(t), [100, 200, 300])
        # a text id with several rows keeps all of them in list order (not sorted by Order)
        self.assertEqual([p["order"] for p in t[100]["pages"]], [2, 1])
        # the gender tags are resolved per gender, as the client's GetText does
        first = t[100]["pages"][0]["content"]
        self.assertEqual((first["en"], first["f"]), ("Page he", "Page she"))
        c = t[100]["pages"][1]["content"]
        self.assertEqual((c["en"], c["f"]), ("He says", "She says"))
        # the title of a gendered row takes the gender key too, so a plain-key hit is a miss (no plain fallback)
        self.assertEqual(t[100]["pages"][1]["title"]["status"], "miss")
        # an empty title stays empty
        self.assertEqual(t[100]["pages"][0]["title"]["status"], "empty")
        # a gallery id with no TextDes row is kept without pages; a TextDes id outside the gallery is only counted
        self.assertFalse(t[300]["has_rows"])
        self.assertEqual((a["td_ids"], a["td_outside"]), (3, 1))
        self.assertNotIn(999, t)
        self.assertEqual([(i["id"], i["has_row"]) for i in a["items"]], [(11, True), (12, False), (13, True)])
        self.assertEqual(a["items"][0]["content"]["en"], "Thing")
        # ItemStory: the key is only appended (no dialog rewrite), so `<key:dialog3>` keeps its place
        it = a["items"][2]["content"]
        self.assertEqual((it["en"], it["f"], it["status"]), ("Item he", "Item she", "en"))
        self.assertEqual((a["cases"][0]["name"]["en"], a["cases"][0]["text"]["status"]), ("Case name", "miss"))

    def test_markup_counts_both_genders(self):
        c = lore.markup_counts([{"en": "<b>x</b> <player_name>", "f": "<i>y</i>"}, {"en": "plain"}])
        self.assertEqual(dict(c), {"b": 2, "player_name": 1, "i": 2})

    def test_markup_line_prints_only_known_tag_names(self):
        data = {"chapters": self.read(lore.read_chapters), "lines": self.read(lore.read_lines),
                "dialogue": self.read(lore.read_dialogue), "choices": self.read(lore.read_choices),
                "plot_index": lore.plot_index_ids(self.lua), "plots": {}}
        data["dialogue"][0]["text"]["en"] = "<b>x</b> <zzgame_tag>y</zzgame_tag> <style>"
        line = [x for x in lore.summarize(data) if x.startswith("markup:")][0]
        self.assertEqual(line, "markup: b 2, style 1, other 2")

    def test_leftover_tally_covers_every_part(self):
        data = {"chapters": self.read(lore.read_chapters), "lines": self.read(lore.read_lines),
                "dialogue": self.read(lore.read_dialogue), "choices": self.read(lore.read_choices),
                "plot_index": lore.plot_index_ids(self.lua), "plots": lore.read_plots(self.lua, self.text, {11111})}
        base = len(lore._all_texts(data))
        # chapters 4, line names 2, steps 3 x 2, plot des and outline 3 x 2, dialogue 4 x 2, choices 3, plot skip 1
        self.assertEqual(base, 4 + 2 + 6 + 6 + 8 + 3 + 1)
        before = [x for x in lore.summarize(data) if x.startswith("shown text")][0]
        cjk0 = int(before.split("holding CJK ")[1].split(" ")[0])
        data["chapters"][0]["name"]["en"] = "x <key:q>"
        data["lines"][0]["steps"][0]["detail"]["en"] = "甲"
        data["dialogue"][0]["speaker"]["en"] = "<key:z>"
        data["plots"][11111]["skip"]["f"] = "甲"
        data["lines"][0]["steps"][0]["plots"][0]["outline"]["en"] = "<key:o>"
        line = [x for x in lore.summarize(data) if x.startswith("shown text")][0]
        self.assertIn("holding <key: 3", line)
        self.assertIn(f"holding CJK {cjk0 + 2}", line)

    def test_plot_des_and_outline_have_a_status(self):
        steps = self.read(lore.read_lines)[0]["steps"]
        p = steps[0]["plots"]
        self.assertEqual((p[0]["des"]["status"], p[1]["des"]["status"]), ("empty", "miss"))
        self.assertEqual(p[0]["outline"]["status"], "empty")

    def test_key_token_in_shown_text_is_a_miss(self):
        t = lore.make_text(self.text, A, False, "Alpha <key:x>", "Alpha <key:x>")
        self.assertEqual(t["status"], "miss")
        self.assertEqual(lore.shown_only("a <key:x>")["status"], "miss")
        self.assertEqual(lore.shown_only("a")["status"], "en")
        self.assertEqual(lore.shown_only("")["status"], "empty")

    def test_a_split_text_with_cjk_left_is_not_english(self):
        # names calls "A;B" split when every part translates; a result that still holds CJK is a miss
        self.assertEqual(lore.make_text(self.text, A + ";" + A, False, "Alpha;甲", "Alpha;甲")["status"], "miss")

    def test_a_logged_error_fails_the_read(self):
        self.lua.execute("local f = ed.TaskModel.GetChapterIdByLineId; "
                         "ed.TaskModel.GetChapterIdByLineId = function(s, i) LOGS[#LOGS + 1] = 'E boom'; return f(s, i) end")
        with self.assertRaises(clientlua.ClientError):
            self.read(lore.read_lines)

    def test_a_config_that_does_not_load_raises(self):
        for cfg, fn in (("Chapter", lore.read_chapters), ("ExplTaskAll", lore.read_lines),
                        ("DialogueTextIndex", lore.read_dialogue), ("DialogueTextIndex", lore.read_choices),
                        ("Plot", lambda l, t: lore.read_plots(l, t, {1})), ("PlotIndex", lambda l, t: lore.plot_index_ids(l)),
                        ("TrustStory", lore.read_hero_stories), ("UnitStory", lore.read_long_story),
                        ("TextDes", lore.read_archive)):
            self.lua.execute(CONFIG)
            self.lua.execute(f"CFG.{cfg} = nil")
            with self.assertRaises(lore.LoreError, msg=cfg):
                fn(self.lua, self.text)

    def test_shown_text_with_cjk_is_a_miss(self):
        self.assertEqual(lore.make_text(self.text, A, False, "still 甲", "still 甲")["status"], "miss")
        self.assertEqual(lore.make_text(self.text, P, False, P, P)["status"], "miss")
        self.assertEqual(lore.make_text(self.text, "壬癸", False, "壬癸", "壬癸")["status"], "placeholder")


UNLISTED = """
CFG.Stage = {[1] = {SeasonType = 101}, [2] = {SeasonType = 104}}
CFG.Chapter[1] = {SeasonType = 102}
CFG['DialogueText/DialogueText_1'] = {
  [1111101] = {Text = '甲乙'},                                   -- in the index: not returned
  [1111150] = {Text = '甲乙', SpeakerName = '甲乙', ChoiceID = 7}, -- a plot that also has indexed rows
  [4444401] = {Text = '丙丁', Gender = true, DGender = true, ChoiceID = 8},
  [4444402] = {Text = '庚辛'},                                   -- a miss
  [4444403] = {Text = ''},
  [4444404] = {Text = 'plain 7', ChoiceID = 9},                  -- a choice that exists nowhere
  [4444405] = {Text = '甲乙', ChoiceID = 5},                      -- a choice only the index lists
}
CFG['DialogueText/DialogueText_2'] = {[5555501] = {Text = '甲乙'}, [3333301] = {Text = ''}}
CFG['DialogueText/DialogueText_3'] = {[3333303] = {Text = ''}}  -- every row indexed
CFG['DialogueChoice/DialogueChoice_1'] = {
  [7] = {{OptionText = '甲乙', StatementId = {1, 2}, LastStatementId = 4, NextID = 6}, {OptionText = ''}},
  [8] = {{OptionText = '丙丁', Gender = true}},
  [20] = {{OptionText = '甲乙'}, {OptionText = '甲乙'}},        -- no row names it
  [5] = {{OptionText = '甲乙'}},                                  -- indexed: not an unindexed choice
}
"""
UFILES = {"text": ["DialogueText/DialogueText_1", "DialogueText/DialogueText_2", "DialogueText/DialogueText_3"],
          "choice": ["DialogueChoice/DialogueChoice_1"]}


@unittest.skipIf(lua54 is None, "lupa not installed")
class UnlistedTest(unittest.TestCase):
    """`read_unlisted` (WEB-7 step 2) on a hand-written client with invented files."""

    def setUp(self):
        self.lua = lua54.LuaRuntime()
        self.lua.execute(WORLD)
        table = langdb.parse(langdb.build([(langdb.text_key(cn), en) for cn, en in PAIRS]))
        clientlua.install_text(self.lua, table)
        self.lua.execute(CONFIG)
        self.lua.execute(UNLISTED)
        self.text = names.Text(table, ignored=("壬癸",))
        self.got = lore.read_unlisted(self.lua, self.text, UFILES)

    def ids(self):
        return [d["id"] for d in self.got["rows"]]

    def test_a_row_in_the_index_is_not_returned_and_an_unlisted_one_has_plot_and_n(self):
        self.assertNotIn(1111101, self.ids())
        self.assertNotIn(3333301, self.ids())
        row = next(d for d in self.got["rows"] if d["id"] == 4444401)
        self.assertEqual((row["plot"], row["n"], row["file"]), (44444, 1, "DialogueText_1"))

    def test_a_plot_with_indexed_and_unindexed_rows_returns_only_the_unindexed(self):
        self.assertEqual([i for i in self.ids() if i // 100 == 11111], [1111150])

    def test_a_gendered_row_gives_both_texts_and_a_miss_keeps_its_status(self):
        by = {d["id"]: d for d in self.got["rows"]}
        self.assertEqual((by[4444401]["text"]["en"], by[4444401]["text"]["f"]), ("He says", "She says"))
        self.assertEqual(by[4444402]["text"]["status"], "miss")
        self.assertEqual(by[4444403]["text"]["status"], "empty")
        self.assertEqual(by[4444404]["text"]["status"], "plain")

    def test_two_files_with_unlisted_rows_are_both_listed_and_one_without_is_not(self):
        self.assertEqual([(f["stem"], f["rows"], f["options"], f["choices"], f["season"]) for f in self.got["files"]],
                         [("1", 6, 5, 3, 102), ("2", 1, 0, 0, None)])  # DialogueText_3 has no unlisted row: not listed; the text and choice file 1 are one entry

    def test_choices_found_in_a_file_found_only_in_the_index_missing_and_unused(self):
        from collections import Counter
        self.assertEqual(Counter(c["choice"] for c in self.got["choices"]), {7: 2, 8: 1, 5: 3})
        self.assertEqual(self.got["choices_missing"], 1)   # choice 9
        self.assertEqual(self.got["choices_unused"], 1)    # choice 20: counted, not returned
        self.assertNotIn(20, {c["choice"] for c in self.got["choices"]})
        self.assertIn(4444404, self.ids())                 # the row of the missing choice is kept
        o = [c for c in self.got["choices"] if c["choice"] == 7]
        self.assertEqual((o[0]["statements"], o[0]["last"], o[0]["next"], o[1]["empty"]), ([1, 2], 4, 6, True))
        self.assertEqual(self.got["pack_season"], 104)

    def test_no_such_rows_gives_empty_lists_and_zero_counts(self):
        got = lore.read_unlisted(self.lua, self.text, {"text": [UFILES["text"][2]], "choice": []})
        self.assertEqual((got["files"], got["rows"], got["choices"], got["choices_missing"], got["choices_unused"]),
                         ([], [], [], 0, 0))

    def test_a_file_that_does_not_load_raises(self):
        with self.assertRaises(lore.LoreError):
            lore.read_unlisted(self.lua, self.text, {"text": ["DialogueText/Nope"], "choice": []})

    def test_the_count_line_and_unlisted_texts(self):
        line = lore._summarize_unlisted(self.got)
        self.assertEqual(line, "unlisted: 7 rows in 2 files outside the index (3 plots); in English 4, plain 1, not translated 2; "
                               "options 5 in 3 choices (2 named by a row, 1 not stored); choices named but not found 1")
        self.assertEqual(len(lore.unlisted_texts({"unlisted": self.got})), 2 * 7 + len(self.got["choices"]))
        self.assertEqual(lore.unlisted_texts({}), [])

    def test_without_files_no_unlisted_key_and_no_line(self):
        data = lore.read_all(self.lua, self.text, with_files=False)
        self.assertNotIn("unlisted", data)
        self.assertFalse(any(x.startswith("unlisted:") for x in lore.summarize(data)))

    def test_read_all_with_files_adds_the_key_and_the_line_last(self):
        from unittest import mock
        with mock.patch.object(lore, "config_files", lambda kind: UFILES[kind]):
            data = lore.read_all(self.lua, self.text)
        self.assertEqual(len(data["unlisted"]["rows"]), 7)
        self.assertTrue(lore.summarize(data)[-1].startswith("unlisted: 7 rows in 2 files"))


class RealPack(unittest.TestCase):
    def test_counts_are_consistent(self):
        try:
            from gamelab.sim import host
            if lua54 is None or not host.available() or names.load_table() is None:
                self.skipTest("no engine host, game files or language table")
        except ImportError as e:
            self.skipTest(str(e))
        lua, text = lore.open_runtime()  # a client error here is a failure, not a skip
        data = lore.read_all(lua, text)
        out = lore.summarize(data)
        self.assertEqual([x.split(":")[0] for x in out[:3]], ["chapters", "steps", "dialogue"])
        # the default output prints only allowlisted tag names
        mk = [x for x in out if x.startswith("markup:")][0]
        printed = {w.rstrip(",") for w in mk[len("markup:"):].split()[0::2]}
        self.assertTrue(printed - {"other"} <= lore.KNOWN_TAGS, printed)
        ids = [d["id"] for d in data["dialogue"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreater(data["no_index"]["text"][1], 0)
        # every step plot the client lists is one of the four modes it keeps
        kinds = {p["kind"] for ln in data["lines"] for s in ln["steps"] for p in s["plots"]}
        self.assertTrue(kinds <= {"Normal", "Blackscene", "Timeline", "CustomTimeline"}, kinds)


if __name__ == "__main__":
    unittest.main()
