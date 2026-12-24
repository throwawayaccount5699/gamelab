"""The story spine of the site, read through the client's own code (WEB-4 step 2).

Why: the site should show what the client's story screen shows (chapters, story lines, steps, plots, dialogue,
choices) in the client's English. The configs hold Chinese source text and the client turns it into English with
`_T`, gendered rows through the rewrite of `names.gender_key` (R4). This module runs the client's functions in the
hosted text runtime (`clientlua.open_text_runtime`), one `clientlua.call` per reader, and keeps only the status of
each text in Python (`names.Text`).

What it reads, and the client code behind each (READ IN CODE, `WORK/decompiled/`):
- chapters: `Chapter` rows; a story line's chapter is `ed.TaskModel.GetChapterIdByLineId`, `lineId // 10000`
  (`hu_game_common2.lua` 70328-70339).
- lines and steps: ids of `ExplTaskAll.ExplLine`, rows through `ed.lookupExplDataTable` (66605-66671). The avatar
  wrappers `getTaskLineName` and `GetTaskStory` read the avatar model, which the host lacks (they log an error and
  return the ungendered lookup, `hu_game_base.lua` 43760-43820), so a gendered text goes through
  `ed.applyGenderMultilanguage` and `_T` once per gender, as `clientlua.gender_text` does.
- plots of a step: `ed.TaskHistoryDialogueTaskStepCell.GetPlotInfoList` with the class as `self`
  (`hu_game_module5.lua` 119334-119485). It runs clean in the host (MEASURED), so the client's own rule is used and
  no Python copy of its patterns exists.
- dialogue: every key of `DialogueTextIndex.DialogueText`, rows through `ed.NCDialogueBase.GetDialogueTextConfig`
  (`hu_game_base.lua` 163384-163437), text through the gender rewrite when the row has `Gender`, then
  `HandleGenderRichText` with a stub `self` (163857-163943). Rows in a `DialogueText/*` file that the index does
  not list are counted, never returned.
- choices: every key of `DialogueTextIndex.DialogueChoice`, rows through `GetDialogueChoiceConfig` (163475-163528).
- plot head: `Plot.SkipText`, the kind from the `Res` file name, the config file from `PlotIndex`.
- hero stories: the `TrustStory` rows of a hero through `ed.TrustUtils.GetStoryConfig(heroId)`, a list in story
  order (`hu_game_common3.lua` 72968-72979). The trust screen walks it with `ipairs`: story `i` is open at once when
  `IsDefaultUnlock`, else when the hero's trust reaches `GetStoryUnlockTrustNeed(hero, i)`, the `Trust` of the
  `TrustReward` row whose `UnlockStoryID` is `i` (72983-73004, 73255-73320).
- long story: `UnitStory` contents of a hero (`ed.HeroStoryView`, `hu_game_module3.lua` 97230-97330).
- archive: `GalleryStoryType` groups (named by `Name`, placed by `ZoneGroupID`), `GalleryTextDes` ids with their
  `TextDes` rows from `ed.GalleryUtils.GetTextDesConfig(id)`, the list of all rows of the id
  (`hu_game_module6.lua` 170326-170338). The client's full reader walks that list in list order with `ipairs` and
  shows each title and content through `NCDialogueBase:GetText(text, Gender)`: the gender rewrite, then
  `HandleGenderRichText` (`hu_game_base.lua` 270598-270700; its other caller in `hu_game_module6.lua` 159016-159017
  shows the first row only, the icon). So pages keep list order and the gender tags are resolved per gender here;
  `<player_name>` is left in the text (the client puts the account's name there at run time). `GalleryItem` ids with
  their `ItemStory` row, whose content has the append-only gender rule of `GetStoryContent`
  (`hu_game_common2.lua` 57058-57092; `names.gender_key(..., rewrite=False)`); `GalleryCase` rows (170120-170257,
  170878-171088).

Plots are `ID // 100` of a dialogue row and lines of a plot are `ID % 100`. That is a reading of the numbers
(MEASURED, `--count` prints it), not of client code: the dialogue graph is a NodeCanvas asset that is not in the work
folder. So the order of lines is by id and that this is the play order is ASSUMED.

lupa and the engine host are imported only inside functions. Nothing here prints a text, a name or an id: `--count`
prints counts only.
"""
import argparse
import re
import sys
from collections import Counter, defaultdict

from gamelab import names
from gamelab.web import clientlua

DIALOGUE_DIRS = {"text": "igame/Config/DialogueText", "choice": "igame/Config/DialogueChoice"}
IN_ENGLISH = ("en", "split")

# Lua shared by every reader: `two(cn, gendered)` is `clientlua.gender_text` for both genders (the client's
# `ed.applyGenderMultilanguage`, then `_T`), `ungendered` otherwise.
_PRELUDE = """
local MALE, FEMALE = enum.AvatarGender.Male, enum.AvatarGender.Female
local AVATAR = enum.GenderLocal.Avatar
local function two(cn, gendered)
  if type(cn) ~= 'string' or cn == '' then return '', '' end
  if gendered then
    return _T(ed.applyGenderMultilanguage(cn, MALE, AVATAR)), _T(ed.applyGenderMultilanguage(cn, FEMALE, AVATAR))
  end
  local s = _T(cn)
  return s, s
end
-- `ItemStory` content (`GetStoryContent`, hu_game_common2.lua 57058-57092): append the key only, no rewrite
local function two_item(cn, gendered)
  if type(cn) ~= 'string' or cn == '' then return '', '' end
  if gendered then return _T(cn .. '<key:male>'), _T(cn .. '<key:female>') end
  local s = _T(cn)
  return s, s
end
-- `NCDialogueBase.HandleGenderRichText` with a stub `self` that answers GetAvatarGender (hu_game_base.lua 163857-163943)
local function rich(text, g)
  local NC = ed.NCDialogueBase
  local stub = setmetatable({GetAvatarGender = function() return g end}, {__index = NC})
  return NC.HandleGenderRichText(stub, text)
end
local function str(v) if type(v) == 'string' then return v end return '' end
local function ids_of(t)
  local ids = {}
  for k in pairs(t) do if type(k) == 'number' then ids[#ids + 1] = k end end
  table.sort(ids)
  return ids
end
local function load(name)
  pcall(function() ed.ConfigMgr:LoadConfigFile(name) end)
  local root = ed.getDataTable(name)
  if type(root) ~= 'table' or next(root) == nil then return nil end
  return root
end
"""

_CHAPTERS = "function()\n" + _PRELUDE + """
  local root = load('Chapter')
  if not root then return nil end
  local out = {}
  for _, id in ipairs(ids_of(root)) do
    local r = root[id]
    local g = r.Gender and true or false
    local row = {id, g}
    for _, f in ipairs({'ChapterName', 'ChapterOrder', 'ChapterText', 'ChapterTip'}) do
      local m, fe = two(r[f], g)
      row[#row + 1] = str(r[f]); row[#row + 1] = m; row[#row + 1] = fe
    end
    out[#out + 1] = row
  end
  return out
end"""

_LINES = "function()\n" + _PRELUDE + """
  local all = load('ExplTaskAll')
  if not all or type(all.ExplLine) ~= 'table' then return nil end
  local cell = ed.TaskHistoryDialogueTaskStepCell
  local E = ed.TaskExplEnum
  local out = {}
  for _, id in ipairs(ids_of(all.ExplLine)) do
    local line = ed.lookupExplDataTable(E.Line, nil, id)
    if type(line) ~= 'table' then error('no ExplLine row for a listed line') end
    local g = line.Gender and true or false
    local nm, nf = two(line.LineName, g)
    local rec = {id = id, chapter = ed.TaskModel.GetChapterIdByLineId(ed.TaskModel, id), ltype = line.LineType or 0,
                 gendered = g, name = {str(line.LineName), nm, nf}, steps = {}}
    local sfx = type(all.ExplStep) == 'table' and all.ExplStep[id]
    local tasks = (sfx and sfx ~= '') and ed.lookupExplDataTable(E.Step, nil, id) or nil
    if type(tasks) == 'table' then
      for _, tid in ipairs(ids_of(tasks)) do
        for _, sid in ipairs(ids_of(tasks[tid])) do
          local s = tasks[tid][sid]
          local sg = s.Gender and true or false
          local sm, sf = two(s.Story, sg)
          local dm, df = two(s.Detail, sg)
          local plots = {}
          for _, p in ipairs(cell.GetPlotInfoList(cell, id, tid, sid) or {}) do
            local pr = ed.lookupDataTable('PlotReview', nil, p.plotID)
            plots[#plots + 1] = {id = p.plotID, kind = str(p.plotType), des = str(p.timelineDes),
                                 des_cn = str(pr and pr.TimelineDes), outline = str(p.outlineText)}
          end
          rec.steps[#rec.steps + 1] = {task = tid, step = sid, gendered = sg, story = {str(s.Story), sm, sf},
                                       detail = {str(s.Detail), dm, df}, plots = plots}
        end
      end
    end
    out[#out + 1] = rec
  end
  return out
end"""

_DIALOGUE = "function()\n" + _PRELUDE + """
  local index = load('DialogueTextIndex')
  index = index and index.DialogueText
  if type(index) ~= 'table' then return nil end
  local NC = ed.NCDialogueBase
  local out = {}
  for _, id in ipairs(ids_of(index)) do
    local r = NC.GetDialogueTextConfig(NC, id)
    if type(r) ~= 'table' then error('no DialogueText row for an indexed id') end
    local g = r.Gender and true or false
    local m, f = two(r.Text, g)
    local sp = _T(str(r.SpeakerName))
    local pm = m
    if g then pm = _T(str(r.Text)) end
    out[#out + 1] = {id, g, str(r.Text), rich(m, MALE), rich(f, FEMALE), str(r.SpeakerName), sp, r.ChoiceID or 0,
                     r.DGender and true or false, rich(pm, MALE)}
  end
  return out
end"""

_CHOICES = "function()\n" + _PRELUDE + """
  local index = load('DialogueTextIndex')
  index = index and index.DialogueChoice
  if type(index) ~= 'table' then return nil end
  local NC = ed.NCDialogueBase
  local out = {}
  for _, id in ipairs(ids_of(index)) do
    local opts = NC.GetDialogueChoiceConfig(NC, id)
    if type(opts) ~= 'table' then error('no DialogueChoice row for an indexed id') end
    for i = 1, #opts do
      local o = opts[i]
      local g = o.Gender and true or false
      local m, f = two(o.OptionText, g)
      local st = {}
      if type(o.StatementId) == 'table' then for j = 1, #o.StatementId do st[j] = o.StatementId[j] end end
      out[#out + 1] = {id, i, g, str(o.OptionText), m, f, st, o.LastStatementId or 0, o.NextID or 0}
    end
  end
  return out
end"""

_PLOTS = "function(wanted)\n" + _PRELUDE + """
  local plot, pidx = load('Plot'), load('PlotIndex')
  if not plot then return nil end
  pidx = pidx and pidx.Plot or {}
  local out = {}
  for i = 1, #wanted do
    local id = wanted[i]
    local r = plot[id]
    if r then
      local g = r.Gender and true or false
      local m, f = two(r.SkipText, g)
      out[#out + 1] = {id, g, str(r.SkipText), m, f, str(r.Res), str(r.Mode), str(pidx[id])}
    end
  end
  return out
end"""

_HEROES = "function(wanted)\n" + _PRELUDE + """
  local root = load('TrustStory')
  if not root then return nil end
  local ids = wanted
  if not ids then ids = ids_of(root) end
  local out = {}
  for i = 1, #ids do
    local hero = ids[i]
    local rec = {hero = hero, stories = {}}
    if root[hero] then
      for j, r in ipairs(ed.TrustUtils.GetStoryConfig(hero)) do
        local g = r.Gender and true or false
        local m, f = two(r.Story, g)
        rec.stories[#rec.stories + 1] = {id = r.StoryID or j, default = r.IsDefaultUnlock and true or false,
                                         trust = ed.TrustUtils.GetStoryUnlockTrustNeed(hero, j),
                                         gendered = g, story = {str(r.Story), m, f}}
      end
    end
    out[#out + 1] = rec
  end
  return out
end"""

_LONG = "function()\n" + _PRELUDE + """
  local root = load('UnitStory')
  if not root then return nil end
  local out = {}
  for _, hero in ipairs(ids_of(root)) do
    local texts = {}
    for _, r in ipairs(root[hero]) do
      for n = 1, 60 do
        local cn = r['Content' .. n]
        if type(cn) == 'string' and cn ~= '' then
          local m, f = two(cn, false)
          texts[#texts + 1] = {cn, m, f}
        end
      end
    end
    out[#out + 1] = {hero = hero, texts = texts}
  end
  return out
end"""

_ARCHIVE = "function()\n" + _PRELUDE + """
  local types, zones = load('GalleryStoryType'), load('ZoneGroup')
  local gtd, td, gi = load('GalleryTextDes'), load('TextDes'), load('GalleryItem')
  local items, cases = load('ItemStory'), load('GalleryCase')
  if not (types and zones and gtd and td and gi and items and cases) then return nil end
  local out = {groups = {}, texts = {}, items = {}, cases = {}}
  local keys = {}
  for k in pairs(types) do keys[#keys + 1] = k end
  table.sort(keys, function(a, b) return tostring(a) < tostring(b) end)
  for _, k in ipairs(keys) do
    local r = types[k]
    local z = zones[r.ZoneGroupID]
    local nm, nf = two(r.Name, false)
    local zm, zf = two(z and z.ZoneGroupName, false)
    out.groups[#out.groups + 1] = {key = tostring(k), order = r.Order or 0, zone = r.ZoneGroupID or 0, has_zone = z ~= nil,
                                   name = {str(r.Name), nm, nf}, zname = {str(z and z.ZoneGroupName), zm, zf}}
  end
  for _, id in ipairs(ids_of(gtd)) do
    local rows = ed.GalleryUtils.GetTextDesConfig(id)
    local rec = {id = id, stype = str(gtd[id].StoryType), order = gtd[id].Order or 0, pages = {}, has_rows = type(rows) == 'table'}
    if rec.has_rows then
      -- the client's reader walks the list with ipairs and shows each title and content through
      -- NCDialogueBase:GetText(text, Gender): the gender rewrite, then the gender tags (hu_game_base.lua ~270598-270700)
      for _, r in ipairs(rows) do
        local g = r.Gender and true or false
        local tm, tf = two(r.Title, g)
        local cm, cf = two(r.Content, g)
        rec.pages[#rec.pages + 1] = {order = r.Order or 0, gendered = g,
                                     title = {str(r.Title), rich(tm, MALE), rich(tf, FEMALE)},
                                     content = {str(r.Content), rich(cm, MALE), rich(cf, FEMALE)}}
      end
    end
    out.texts[#out.texts + 1] = rec
  end
  for _, id in ipairs(ids_of(gi)) do
    local r = items[id]
    local rec = {id = id, stype = str(gi[id].StoryType), has_row = r ~= nil}
    if r then
      local g = r.Gender and true or false
      local m, f = two_item(r.Content, g)
      rec.gendered = g
      rec.content = {str(r.Content), m, f}
    end
    out.items[#out.items + 1] = rec
  end
  for _, id in ipairs(ids_of(cases)) do
    local r = cases[id]
    local g = r.Gender and true or false
    local nm, nf = two(r.CaseName, g)
    local tm, tf = two(r.Text, g)
    out.cases[#out.cases + 1] = {id = id, gendered = g, name = {str(r.CaseName), nm, nf}, text = {str(r.Text), tm, tf}}
  end
  local outside, n = 0, 0
  for id in pairs(td) do n = n + 1; if gtd[id] == nil then outside = outside + 1 end end
  out.td_ids, out.td_outside = n, outside
  return out
end"""

_NO_INDEX = """function(kind, files)
  local index = ed.getDataTable('DialogueTextIndex')[kind]
  local rows, outside = 0, 0
  for i = 1, #files do
    local name = files[i]
    pcall(function() ed.ConfigMgr:LoadConfigFile(name) end)
    local root = ed.getDataTable(name)
    if type(root) ~= 'table' then error('config ' .. name .. ' did not load') end
    for id, v in pairs(root) do
      if kind == 'DialogueChoice' then
        for _ in ipairs(v) do rows = rows + 1; if index[id] == nil then outside = outside + 1 end end
      else
        rows = rows + 1
        if index[id] == nil then outside = outside + 1 end
      end
    end
  end
  return rows, outside
end"""


_UNLISTED = "function(tfiles, cfiles)\n" + _PRELUDE + """
  local index = load('DialogueTextIndex')
  local itext, ichoice = index and index.DialogueText, index and index.DialogueChoice
  if type(itext) ~= 'table' or type(ichoice) ~= 'table' then return nil, 'DialogueTextIndex' end
  local NC = ed.NCDialogueBase
  local chapters = load('Chapter')
  local files, rows, named, unl = {}, {}, {}, {}
  local function info(name)  -- the text and the choice file of one number are one entry
    local key = name:match('(%d+)$') or name
    local f = files[key]
    if not f then
      local num = tonumber(key)
      local ch = num and chapters and chapters[num]
      f = {name = key, rows = 0, options = 0, choices = 0, season = ch and ch.SeasonType}
      files[key] = f
    end
    return f
  end
  local function opt(id, i, o)
    local g = o.Gender and true or false
    local m, f = two(o.OptionText, g)
    local st = {}
    if type(o.StatementId) == 'table' then for j = 1, #o.StatementId do st[j] = o.StatementId[j] end end
    return {id, i, g, str(o.OptionText), m, f, st, o.LastStatementId or 0, o.NextID or 0}
  end
  for _, name in ipairs(tfiles) do
    local root = load(name)
    if root == nil then return nil, name end
    for _, id in ipairs(ids_of(root)) do
      if itext[id] == nil then
        local r = root[id]
        local g = r.Gender and true or false
        local m, f = two(r.Text, g)
        local pm = m
        if g then pm = _T(str(r.Text)) end
        rows[#rows + 1] = {name, id, g, str(r.Text), rich(m, MALE), rich(f, FEMALE), str(r.SpeakerName),
                           _T(str(r.SpeakerName)), r.ChoiceID or 0, r.DGender and true or false, rich(pm, MALE)}
        if (r.ChoiceID or 0) ~= 0 then named[r.ChoiceID] = true end
        info(name).rows = info(name).rows + 1
      end
    end
  end
  for _, name in ipairs(cfiles) do
    local root = load(name)
    if root == nil then return nil, name end
    for _, id in ipairs(ids_of(root)) do
      if ichoice[id] == nil then
        unl[id] = root[id]
        local fi = info(name)
        fi.choices = fi.choices + 1
        fi.options = fi.options + #root[id]
      end
    end
  end
  local opts, missing, unused = {}, 0, 0
  for _, id in ipairs(ids_of(named)) do
    local list = unl[id]
    if list == nil and ichoice[id] ~= nil then list = NC.GetDialogueChoiceConfig(NC, id) end
    if type(list) ~= 'table' then
      missing = missing + 1
    else
      for i = 1, #list do opts[#opts + 1] = opt(id, i, list[i]) end
    end
  end
  for id in pairs(unl) do if not named[id] then unused = unused + 1 end end
  local flist = {}
  for _, f in pairs(files) do flist[#flist + 1] = f end
  table.sort(flist, function(a, b) return tostring(a.name) < tostring(b.name) end)
  return {files = flist, rows = rows, choices = opts, missing = missing, unused = unused}
end"""


class LoreError(RuntimeError):
    """A config the build needs did not load, or a client function did not return what the reader needs."""


def _arr(t):
    return [t[i] for i in range(1, len(t) + 1)]


def open_runtime(table=None):
    """(lua, text): the hosted runtime whose `_T` reads the English table, and `names.Text` for statuses.
    `LoreError` when the work folder holds no language table."""
    if table is None:
        table = names.load_table()
    if table is None:
        raise LoreError("no language table in the work folder")
    lua, ignored, _ = clientlua.open_text_runtime(table)
    return lua, names.Text(table, ignored)


def status_pair(text, cn, gendered, rewrite=True):
    """(status for male, status for female) of the source string `cn`, by `names.Text` (R1 to R4). `rewrite=False`
    is the append-only key of `ItemStory`."""
    if gendered:
        return text.tr(cn, "male", rewrite)[1], text.tr(cn, "female", rewrite)[1]
    s = text.tr(cn)[1]
    return s, s


def _combine(sm, sf):
    if sm == sf:
        return sm
    for bad in ("miss", "placeholder", "plain"):
        if bad in (sm, sf):
            return bad
    return sm if sm != "empty" else sf


def make_text(text, cn, gendered, shown_m, shown_f, rewrite=True):
    """{"en", "f" (only when it differs), "status", "cn_len"} for one string. `shown_*` is what the client's `_T`
    returned. A string that `names` calls en or split but whose result still holds CJK or `<key:` is `miss`.
    No Chinese source is kept."""
    sm, sf = status_pair(text, cn, gendered, rewrite)
    status = _combine(sm, sf)
    shown_m, shown_f = str(shown_m), str(shown_f)
    if status in IN_ENGLISH + ("plain",) and ("<key:" in shown_m or "<key:" in shown_f):
        status = "miss"
    if status in IN_ENGLISH and (names.CJK.search(shown_m) or names.CJK.search(shown_f)):
        status = "miss"
    out = {"en": shown_m, "status": status, "sm": sm, "sf": sf}
    if shown_f != shown_m:
        out["f"] = shown_f
    return out


def _text(text, triple, gendered, rewrite=True):
    cn, m, f = (str(x) for x in _arr(triple))
    return make_text(text, cn, gendered, m, f, rewrite)


def shown_only(shown):
    """{"en", "status"} for a client-built text that has no single source string (a plot outline): `empty`, `miss`
    when it still holds CJK or `<key:`, else `en`."""
    shown = str(shown)
    if shown == "":
        return {"en": "", "status": "empty"}
    bad = names.CJK.search(shown) or "<key:" in shown
    return {"en": shown, "status": "miss" if bad else "en"}


def read_chapters(lua, text):
    """[{"id", "name", "order", "text", "tip"}] for every `Chapter` row, ordered by id. `LoreError` when the
    config does not load."""
    rows = clientlua.call(lua, lua.eval(_CHAPTERS))[0]
    if rows is None:
        raise LoreError("config Chapter did not load")
    out = []
    for r in _arr(rows):
        v = _arr(r)
        g = bool(v[1])
        item = {"id": int(v[0])}
        for n, key in enumerate(("name", "order", "text", "tip")):
            cn, m, f = (str(x) for x in v[2 + 3 * n: 5 + 3 * n])
            item[key] = make_text(text, cn, g, m, f)
        out.append(item)
    return out


def read_lines(lua, text):
    """[{"id", "chapter", "type", "name", "steps": [{"task", "step", "story", "detail", "plots"}]}] for every id of
    `ExplTaskAll.ExplLine`, in id order. A step keeps no story text when it has none; a line keeps no steps when it
    has none. `plots` is the client's own list for the step (each {"id", "kind", "des" and "outline", both with a status}); a plot used by
    several steps appears under each. `LoreError` when `ExplTaskAll` does not load."""
    rows = clientlua.call(lua, lua.eval(_LINES))[0]
    if rows is None:
        raise LoreError("config ExplTaskAll did not load")
    out = []
    for r in _arr(rows):
        g = bool(r["gendered"])
        line = {"id": int(r["id"]), "chapter": int(r["chapter"]), "type": int(r["ltype"]),
                "name": _text(text, r["name"], g), "steps": []}
        for s in _arr(r["steps"]):
            sg = bool(s["gendered"])
            line["steps"].append({
                "task": int(s["task"]), "step": int(s["step"]),
                "story": _text(text, s["story"], sg), "detail": _text(text, s["detail"], sg),
                "plots": [{"id": int(p["id"]), "kind": str(p["kind"]),
                           "des": make_text(text, str(p["des_cn"]), False, str(p["des"]), str(p["des"])),
                           "outline": shown_only(p["outline"])} for p in _arr(s["plots"])]})
        out.append(line)
    return out


def read_dialogue(lua, text):
    """[{"id", "plot", "n", "speaker", "text", "choice", "dgender"}] for every key of
    `DialogueTextIndex.DialogueText`, in id order. `plot` is `id // 100` and `n` is `id % 100`. `text` holds the
    shown English for male (`en`) and female (`f`, when different). `LoreError` when the index does not load."""
    rows = clientlua.call(lua, lua.eval(_DIALOGUE))[0]
    if rows is None:
        raise LoreError("config DialogueTextIndex did not load")
    out = []
    for r in _arr(rows):
        i, g, cn, m, f, sp_cn, sp, choice, dg, pm = _arr(r)
        i = int(i)
        out.append({"id": i, "plot": i // 100, "n": i % 100, "speaker": make_text(text, str(sp_cn), False, sp, sp),
                    "text": make_text(text, str(cn), bool(g), m, f), "gendered": bool(g), "choice": int(choice),
                    "dgender": bool(dg),
                    "plain": make_text(text, str(cn), False, pm, pm)["status"]})
    return out


def read_choices(lua, text):
    """[{"choice", "i", "text", "statements", "last", "next"}] for every option of every key of
    `DialogueTextIndex.DialogueChoice`, in id order. `LoreError` when the index does not load."""
    rows = clientlua.call(lua, lua.eval(_CHOICES))[0]
    if rows is None:
        raise LoreError("config DialogueTextIndex did not load")
    out = []
    for r in _arr(rows):
        cid, i, g, cn, m, f, st, last, nxt = _arr(r)
        out.append({"choice": int(cid), "i": int(i), "text": make_text(text, str(cn), bool(g), m, f),
                    "empty": str(cn) == "", "statements": [int(x) for x in _arr(st)], "last": int(last),
                    "next": int(nxt)})
    return out


def read_plots(lua, text, wanted):
    """{plot id: head} for the plot ids in `wanted` that have a `Plot` row: skip text (status and English), `kind`
    (the word before the digits in the `Res` file name), `mode`, and `file` (the config file `PlotIndex` names).
    Ids with no row are left out. `LoreError` when `Plot` does not load."""
    rows = clientlua.call(lua, lua.eval(_PLOTS), lua.table_from(sorted(wanted)))[0]
    if rows is None:
        raise LoreError("config Plot did not load")
    out = {}
    for r in _arr(rows):
        i, g, cn, m, f, res, mode, file = _arr(r)
        base = str(res).rsplit("/", 1)[-1].rsplit(".", 1)[0]
        kind = base.rstrip("0123456789").rstrip("_")
        out[int(i)] = {"skip": make_text(text, str(cn), bool(g), m, f), "kind": kind, "mode": str(mode),
                       "file": str(file)}
    return out


def read_hero_stories(lua, text, heroes=None):
    """{hero id: [{"id", "default", "trust", "story"}]} from `TrustStory` through `ed.TrustUtils.GetStoryConfig`, stories in
    the client's list order. `heroes` is a list of hero ids (a hero with no row gets `[]`); by default the keys of
    `TrustStory`. `LoreError` when `TrustStory` does not load."""
    arg = None if heroes is None else lua.table_from(list(heroes))
    rows = clientlua.call(lua, lua.eval(_HEROES), arg)[0]
    if rows is None:
        raise LoreError("config TrustStory did not load")
    out = {}
    for r in _arr(rows):
        out[int(r["hero"])] = [{"id": int(s["id"]), "default": bool(s["default"]), "trust": int(s["trust"] or 0),
                                "story": _text(text, s["story"], bool(s["gendered"]))} for s in _arr(r["stories"])]
    return out


def read_long_story(lua, text):
    """{hero id: [text]} for every non-empty `ContentN` string of the hero's `UnitStory` rows. `LoreError` when
    `UnitStory` does not load."""
    rows = clientlua.call(lua, lua.eval(_LONG))[0]
    if rows is None:
        raise LoreError("config UnitStory did not load")
    return {int(r["hero"]): [_text(text, t, False) for t in _arr(r["texts"])] for r in _arr(rows)}


def read_archive(lua, text):
    """The archive: {"groups", "texts", "items", "cases", "td_ids", "td_outside"}.
    groups: story types with `name` and the `ZoneGroup` name `zname`. texts: every `GalleryTextDes` id with its
    pages (every `TextDes` row of the id, in `Order`; a `TextDes` id the gallery does not list is not returned,
    only counted in `td_outside`). items: every `GalleryItem` id with its `ItemStory` text, `content` None when it
    has no row. cases: every `GalleryCase` row. `LoreError` when a config does not load."""
    r = clientlua.call(lua, lua.eval(_ARCHIVE))[0]
    if r is None:
        raise LoreError("a config of the archive did not load (GalleryStoryType, ZoneGroup, GalleryTextDes, TextDes, "
                        "GalleryItem, ItemStory or GalleryCase)")
    out = {"groups": [], "texts": [], "items": [], "cases": [], "td_ids": int(r["td_ids"]),
           "td_outside": int(r["td_outside"])}
    for g in _arr(r["groups"]):
        out["groups"].append({"key": str(g["key"]), "order": g["order"], "zone": int(g["zone"]),
                              "name": _text(text, g["name"], False),
                              "zone_name": _text(text, g["zname"], False) if g["has_zone"] else None})
    for t in _arr(r["texts"]):
        out["texts"].append({"id": int(t["id"]), "type": str(t["stype"]), "order": t["order"],
                             "has_rows": bool(t["has_rows"]),
                             "pages": [{"order": p["order"], "title": _text(text, p["title"], bool(p["gendered"])),
                                        "content": _text(text, p["content"], bool(p["gendered"]))}
                                       for p in _arr(t["pages"])]})
    for i in _arr(r["items"]):
        out["items"].append({"id": int(i["id"]), "type": str(i["stype"]), "has_row": bool(i["has_row"]),
                             "content": _text(text, i["content"], bool(i["gendered"]), False) if i["has_row"] else None})
    for c in _arr(r["cases"]):
        g = bool(c["gendered"])
        out["cases"].append({"id": int(c["id"]), "name": _text(text, c["name"], g), "text": _text(text, c["text"], g)})
    return out


def count_no_index(lua, files):
    """(rows_in_files, rows_in_no_index) for the config files `files` of one kind: `DialogueText/...` names, or
    `DialogueChoice/...` names (counted per option). A file that does not load raises."""
    kind = "DialogueChoice" if files and files[0].startswith("DialogueChoice") else "DialogueText"
    rows, outside = clientlua.call(lua, lua.eval(_NO_INDEX), kind, lua.table_from(list(files)))
    return int(rows), int(outside)


def config_files(kind):
    """Names ("DialogueText/DialogueText_1001", ...) of every sub-table file of `kind` ("text" or "choice") in the
    work folder's `igame/Config`, sorted. `LoreError` when there are none."""
    from gamelab import paths
    folder = paths.work_dir() / DIALOGUE_DIRS[kind]
    files = sorted(folder.glob("*.luae"))
    if not files:
        raise LoreError(f"no config files in {DIALOGUE_DIRS[kind]}")
    return [f"{folder.name}/{f.stem}" for f in files]


def read_unlisted(lua, text, files=None):
    """The dialogue the index does not list (WEB-7): {"files", "pack_season", "rows", "choices", "choices_missing",
    "choices_unused"}. `files` is {"text": [...], "choice": [...]} config names (default `config_files`). rows: every row of
    those files whose id is not a key of `DialogueTextIndex.DialogueText`, in the `read_dialogue` shape plus `file`,
    read straight from the file table through the same `two` and `rich` steps (the client's own accessor logs an error
    for such an id). choices: the options, in the `read_choices` shape, of every choice id a returned row names: from an
    unindexed choice file when it has one, else through `GetDialogueChoiceConfig` when the index lists it. A named
    choice found in neither is counted in `choices_missing` (its row is kept); an unindexed choice no row names is
    counted in `choices_unused`. files: [{"stem", "rows", "options", "choices", "season"}], one per file number (the text
    and the choice file that end in the same number are one entry; `stem` is that number as text) that holds such
    rows or options; `season` is the `SeasonType` of the `Chapter` row whose id is that number
    (an ASSUMED link, MEASURED to match), else None. `LoreError` when a file or the index does not load."""
    from gamelab.web import skills
    files = files or {"text": config_files("text"), "choice": config_files("choice")}
    got = clientlua.call(lua, lua.eval(_UNLISTED), lua.table_from(list(files["text"])), lua.table_from(list(files["choice"])))
    if got[0] is None:
        raise LoreError(f"config {got[1]} did not load")
    r = got[0]
    rows = []
    for x in _arr(r["rows"]):
        file, i, g, cn, m, f, sp_cn, sp, choice, dg, pm = _arr(x)
        i = int(i)
        rows.append({"id": i, "plot": i // 100, "n": i % 100, "speaker": make_text(text, str(sp_cn), False, sp, sp),
                     "text": make_text(text, str(cn), bool(g), m, f), "gendered": bool(g), "choice": int(choice),
                     "dgender": bool(dg), "plain": make_text(text, str(cn), False, pm, pm)["status"],
                     "file": str(file).rsplit("/", 1)[-1]})
    choices = []
    for x in _arr(r["choices"]):
        cid, i, g, cn, m, f, st, last, nxt = _arr(x)
        choices.append({"choice": int(cid), "i": int(i), "text": make_text(text, str(cn), bool(g), m, f),
                        "empty": str(cn) == "", "statements": [int(v) for v in _arr(st)], "last": int(last),
                        "next": int(nxt)})
    info = [{"stem": str(f["name"]), "rows": int(f["rows"]), "options": int(f["options"]),
             "choices": int(f["choices"]), "season": None if f["season"] is None else int(f["season"])}
            for f in _arr(r["files"]) if f["rows"] or f["options"]]
    return {"files": info, "pack_season": skills.pack_season(lua), "rows": rows, "choices": choices,
            "choices_missing": int(r["missing"]), "choices_unused": int(r["unused"])}


def read_all(lua, text, with_files=True):
    """Everything `summarize` needs, read through the client. `with_files` also counts rows in files the index
    does not list (needs the work folder's config directory)."""
    data = {"chapters": read_chapters(lua, text), "lines": read_lines(lua, text),
            "dialogue": read_dialogue(lua, text), "choices": read_choices(lua, text)}
    wanted = {p["id"] for ln in data["lines"] for s in ln["steps"] for p in s["plots"]}
    wanted |= {d["plot"] for d in data["dialogue"]}
    data["plots"] = read_plots(lua, text, wanted)
    data["heroes"] = read_hero_stories(lua, text)
    data["long_story"] = read_long_story(lua, text)
    data["archive"] = read_archive(lua, text)
    data["plot_index"] = plot_index_ids(lua)
    if with_files:
        data["no_index"] = {"text": count_no_index(lua, config_files("text")),
                            "choice": count_no_index(lua, config_files("choice"))}
        data["unlisted"] = read_unlisted(lua, text)
    return data


def plot_index_ids(lua):
    """The set of plot ids that `PlotIndex.Plot` lists (an "indexed plot"). `LoreError` when it does not load."""
    got = clientlua.call(lua, lua.eval("""function()
      pcall(function() ed.ConfigMgr:LoadConfigFile('PlotIndex') end)
      local r = ed.getDataTable('PlotIndex')
      if type(r) ~= 'table' or type(r.Plot) ~= 'table' then return nil end
      local o = {}
      for k in pairs(r.Plot) do if type(k) == 'number' then o[#o + 1] = k end end
      return o
    end"""))[0]
    if got is None:
        raise LoreError("config PlotIndex did not load")
    return {int(x) for x in _arr(got)}


def _english(item):
    return item["status"] in IN_ENGLISH


def summarize(data):
    """The `--count` lines (counts only), from `read_all`'s result."""
    ch, lines, dlg, chs = data["chapters"], data["lines"], data["dialogue"], data["choices"]
    chapter_ids = {c["id"] for c in ch}
    in_chapter = sum(1 for ln in lines if ln["chapter"] in chapter_ids)
    lines_named = sum(1 for ln in lines if _english(ln["name"]))
    out = [f"chapters: {sum(1 for c in ch if _english(c['name']))} of {len(ch)} named; "
           f"story lines {in_chapter} of {len(lines)} in a chapter (named {lines_named})"]

    steps = [s for ln in lines for s in ln["steps"]]
    with_story = [s for s in steps if s["story"]["status"] != "empty"]
    story_en = sum(1 for s in with_story if _english(s["story"]))
    entries = [p["id"] for s in steps for p in s["plots"]]
    dlg_plots = {d["plot"] for d in dlg}
    out.append(f"steps: {len(steps)}; story text {story_en} of {len(with_story)} in English; plot entries by the "
               f"client's rule {len(entries)} ({len(set(entries))} plots, "
               f"{len(set(entries) & dlg_plots)} with dialogue)")

    left_out = Counter(d["text"]["status"] for d in dlg if d["text"]["status"] in ("empty", "plain"))
    counted = [d for d in dlg if d["text"]["status"] not in ("empty", "plain")]
    rule = sum(1 for d in counted if _english(d["text"]))
    plain_rule = sum(1 for d in counted if d["plain"] in IN_ENGLISH)
    no_index = data.get("no_index")
    tail = f"; {no_index['text'][1]} rows in no index" if no_index else ""
    out.append(f"dialogue: {rule} of {len(counted)} indexed lines in English for both genders "
               f"({plain_rule} without the gender rule){tail}")
    out.append(f"dialogue left out of that count: empty {left_out['empty']}, plain {left_out['plain']} "
               f"(of {len(dlg)} indexed lines)")
    kinds = Counter(d["text"]["status"] for d in counted if not _english(d["text"]))
    out.append("dialogue not in English: " + ", ".join(f"{k} {kinds[k]}" for k in sorted(kinds)))

    groups = defaultdict(set)
    for d in dlg:
        groups[d["plot"]].add(d["n"])
    from_01 = sum(1 for v in groups.values() if v == set(range(1, len(v) + 1)))
    plot_index = data["plot_index"]
    rows_indexed = sum(len(v) for g, v in groups.items() if g in plot_index)
    in_no_plot = sum(1 for g in groups if g not in plot_index)
    with_st = [o for o in chs if o["statements"]]
    ascending = sum(1 for o in with_st if o["statements"] == sorted(o["statements"]))
    out.append(f"order: {from_01} of {len(groups)} plots number their lines from 01; {rows_indexed} of {len(dlg)} "
               f"rows in an indexed plot ({in_no_plot} plots in no plot table); choice branches ascending "
               f"{ascending} of {len(with_st)}")

    options = [o for o in chs if not o["empty"]]
    opt_en = sum(1 for o in options if _english(o["text"]))
    tail = f"; {no_index['choice'][1]} options in no index" if no_index else ""
    out.append(f"choices: {opt_en} of {len(options)} options in English{tail}")

    if "heroes" in data:
        out.extend(_summarize_stories(data))

    mk = markup_counts(_all_texts(data))
    known = {k: v for k, v in mk.items() if k in KNOWN_TAGS}
    other = sum(v for k, v in mk.items() if k not in KNOWN_TAGS)
    out.append("markup: " + ", ".join([f"{k} {v}" for k, v in sorted(known.items())] + [f"other {other}"]))

    shown = _all_texts(data)
    out.append(f"shown text still holding <key: {sum(1 for t in shown if '<key:' in t['en'] or '<key:' in t.get('f', ''))}"
               f", holding CJK {sum(1 for t in shown if names.CJK.search(t['en']) or names.CJK.search(t.get('f', '')))}"
               f" (of {len(shown)} texts)")
    if "unlisted" in data:
        out.append(_summarize_unlisted(data["unlisted"]))
    return out


def _summarize_unlisted(u):
    """The `unlisted:` line of `--count`, counts only."""
    rows = u["rows"]
    english = sum(1 for d in rows if _english(d["text"]))
    plain = sum(1 for d in rows if d["text"]["status"] == "plain")
    options = sum(f["options"] for f in u["files"])
    choices = sum(f["choices"] for f in u["files"])
    return (f"unlisted: {len(rows)} rows in {len(u['files'])} files outside the index ({len({d['plot'] for d in rows})} "
            f"plots); in English {english}, plain {plain}, not translated {len(rows) - english - plain}; options "
            f"{options} in {choices} choices ({choices - u['choices_unused']} named by a row, {u['choices_unused']} not "
            f"stored); choices named but not found {u['choices_missing']}")


def unlisted_texts(data):
    """Every shown text of the rows outside the index: row texts and speakers, and the options of their choices. Empty
    without `data["unlisted"]`."""
    u = data.get("unlisted")
    if not u:
        return []
    return [t for d in u["rows"] for t in (d["text"], d["speaker"])] + [o["text"] for o in u["choices"]]


def _all_texts(data):
    """Every shown text of every part (for the leftover tally and the markup count): chapters, line names, step
    stories and details, plot descriptions and outlines and skip texts, dialogue and speakers, choices, hero
    stories, the long story and the archive."""
    out = []
    for c in data.get("chapters", []):
        out += [c["name"], c["order"], c["text"], c["tip"]]
    for ln in data.get("lines", []):
        out.append(ln["name"])
        for st in ln["steps"]:
            out += [st["story"], st["detail"]]
            for p in st["plots"]:
                out += [p["des"], p["outline"]]
    for d in data.get("dialogue", []):
        out += [d["text"], d["speaker"]]
    out += [o["text"] for o in data.get("choices", [])]
    out += [h["skip"] for h in data.get("plots", {}).values()]
    out += [s["story"] for v in data.get("heroes", {}).values() for s in v]
    out += [t for v in data.get("long_story", {}).values() for t in v]
    a = data.get("archive")
    if a:
        out += [g["name"] for g in a["groups"]] + [g["zone_name"] for g in a["groups"] if g["zone_name"]]
        out += [t for x in a["texts"] for p in x["pages"] for t in (p["title"], p["content"])]
        out += [i["content"] for i in a["items"] if i["content"]]
        out += [t for c in a["cases"] for t in (c["name"], c["text"])]
    return out


# Tags of the rich-text markup the client's UI library defines. Only these names are ever printed; any other tag
# name taken from the text is counted under "other" (default output must not carry strings from the game).
KNOWN_TAGS = frozenset("a align allcaps alpha b br color cspace font gradient i indent line-height link lowercase "
                       "margin mark material mspace nobr noparse page pos quad rotate s scale size smallcaps space "
                       "sprite strikethrough style sub sup u underline uppercase voffset width".split())

_TAG = re.compile(r"</?([A-Za-z_][A-Za-z0-9_]*)")


def markup_counts(texts):
    """Counter of markup tag names (`<name ...>` and `</name>` each count once) over the shown texts, male and
    female."""
    c = Counter()
    for t in texts:
        for s in (t["en"], t.get("f", "")):
            c.update(m.group(1) for m in _TAG.finditer(s))
    return c


def _summarize_stories(data):
    heroes, long_story, a = data["heroes"], data["long_story"], data["archive"]
    stories = [s for v in heroes.values() for s in v]
    in_en = sum(1 for s in stories if _english(s["story"]))
    long_en = sum(1 for v in long_story.values() if any(_english(t) for t in v))
    out = [f"hero stories: {in_en} of {len(stories)} in English ({sum(1 for v in heroes.values() if v)} heroes); "
           f"long story {long_en} of {len(long_story)} heroes"]
    pages = [p for t in a["texts"] for p in t["pages"]]
    title_ok = ("en", "split", "empty", "plain")
    pages_en = sum(1 for p in pages if _english(p["content"]) and p["title"]["status"] in title_ok)
    named = sum(1 for g in a["groups"] if _english(g["name"]))
    items_en = sum(1 for i in a["items"] if i["content"] and _english(i["content"]))
    out.append(f"archive: {len(a['texts'])} texts, {pages_en} of {len(pages)} pages in English, {named} of "
               f"{len(a['groups'])} groups named; item stories {items_en} of {len(a['items'])}; cases "
               f"{sum(1 for c in a['cases'] if _english(c['name']))} of {len(a['cases'])} names, "
               f"{sum(1 for c in a['cases'] if _english(c['text']))} of {len(a['cases'])} texts")
    out.append(f"archive details: {sum(1 for p in pages if p['title']['status'] == 'empty')} pages with an empty "
               f"title; {sum(1 for i in a['items'] if not i['has_row'])} gallery items with no row; "
               f"{sum(1 for t in a['texts'] if not t['has_rows'])} gallery texts with no row; "
               f"{a['td_outside']} of {a['td_ids']} text ids outside the gallery (not returned)")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--count", action="store_true", help="print the counts of every part; stores nothing")
    args = ap.parse_args(argv)
    if not args.count:
        ap.print_help()
        return 2
    lua, text = open_runtime()
    for line in summarize(read_all(lua, text)):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
