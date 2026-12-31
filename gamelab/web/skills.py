"""Hero skills and the keyword glossary through the client's own helpers (WEB-2 step 7).

Why: the hero page shows what the client's hero panel shows. The skill list is `ed.HeroUtils.GetHeroAllDisplaySkills`
(rows with `IsShow`, sorted by `SkillLevel`), the text with its numbers is `ed.HeroModel.GetFormattingSkillDescription`
(`T`, then `ed.formatSkillDescription`), and a link popup reads `SkillKeywords.DisplayTips`, else
`UnitAttr.SkillDesTips`, else `HyperLink.Content` (READ IN CODE `WORK/decompiled/hu_game_common1.lua` 389645-389686,
396420-396502; `hu_game_base.lua` 269790-269850). Every call into the client goes through `clientlua.call`.

Facts read for this step (READ IN CODE, `WORK/decompiled`):
- Display slots: `ed.HeroConfig.MasterySkillSlot = 4`, `ExclusiveSkillSlot = 5`, `AwakeSkillSlot = 6`,
  `SeasonSkillSlot = 7` (`hu_game_common1.lua` 392209-392212). `ed.HeroConfig` is not loaded in the host.
- Unlock fields, as `ed.Unit` compares them (`hu_game_module1.lua` 134042-134075, `hu_game_common1.lua` 387213-387300):
  `UnlockLevel` against the unit's `_skillUnlockLevel` (its level, or the standard level of the stage),
  `UnlockExclusive` against the exclusive weapon level (`unit.exclusive`; -1 or nil means none needed),
  `UnlockMastery` against the mastery level (`unit.masteryLevel`), `UnlockAwakenLevel` against `unit.awakenLevel`,
  `UnlockSeasonLevel` against the EP level (`IsEpSkillUnlock`), `UnlockByImba` is a flag the loop tests as a boolean.
- `SkillKeywords.DisplayContent` is read by no code and never read here: the three `DisplayContent` readers in the
  decompiled client belong to other tables (two `ChampionshipGuessQuestion` lookups, `hu_game_module11.lua` 109473 and
  135213, and a grid reward cell, `hu_game_module10.lua` 189538), and the link popup reads `DisplayTips` and
  `DisplayPic` (`hu_game_base.lua` 269804-269943). A keyword row with a picture and no tip is shown by the client as
  a picture alone (the view hides the picture only when it is nil or empty, `hu_game_common2.lua` 144559-144607), so
  the glossary kind is `picture`.

The formatter needs the three inputs the server supplies (`clientlua.set_env`); without them it raises on
`isClientInEp`, or with a small server time returns one fallback sentence for every skill (MEASURED, plan WEB-2).
A text is stored as {"src", "en", "status"} with `names.Text` statuses. The formatter reads a whole string through `T`,
so a `;` list that `names.Text` calls `split` comes back Chinese: a formatted text that still holds a CJK character is
stored as `miss`, and a page never shows T's output for it.

lupa and the host are imported only inside functions.
"""
import argparse
import re
import sys

from gamelab import names
from gamelab.web import clientlua, heroes, richtext

COLOR = "FFFFFF"
UNLOCK = ("UnlockLevel", "UnlockExclusive", "UnlockMastery", "UnlockAwakenLevel", "UnlockSeasonLevel", "UnlockByImba")
ROW_FIELDS = ("SkillID", "Slot", "DisplaySlot", "SkillLevel", "SkillType", "CD") + UNLOCK
LINK = re.compile(r"<link=([^<>]*)>")

_ROWS = """function(tid, ep, fields)
  local rows = ed.HeroUtils.GetHeroAllDisplaySkills(tid, ep)
  local out = {}
  for i, r in ipairs(rows) do
    local o = {}
    for _, f in ipairs(fields) do local v = r[f]; if v == nil then v = false end; o[f] = v end
    out[i] = o
  end
  return out
end"""

_FORMAT = """function(tid, ids, color)
  local out = {}
  for i, id in ipairs(ids) do out[i] = ed.HeroModel.GetFormattingSkillDescription(tid, id, color) or false end
  return out
end"""

_SEASON = """function(tid, fields, color)
  local rows = ed.HeroUtils.GetHeroAllDisplaySkills(tid, true)
  local out = {}
  for i, r in ipairs(rows) do
    local o = {}
    for _, f in ipairs(fields) do local v = r[f]; if v == nil then v = false end; o[f] = v end
    o.text = ed.formatSkillDescription(T('k', r.Description), r, color, nil) or false
    out[i] = o
  end
  return out
end"""

_SEASON_KEYS = """function()
  pcall(function() ed.ConfigMgr:LoadConfigFile('UnitSeasonSkill') end)
  local out = {}
  for k in pairs(ed.getDataTable('UnitSeasonSkill')) do out[#out + 1] = k end
  table.sort(out)
  return out
end"""

_PACK_SEASON = """function()
  pcall(function() ed.ConfigMgr:LoadConfigFile('Stage') end)
  local m = 0
  for _, r in pairs(ed.getDataTable('Stage')) do if type(r.SeasonType) == 'number' and r.SeasonType > m then m = r.SeasonType end end
  return m
end"""

_KEYWORDS = """function()
  pcall(function() ed.ConfigMgr:LoadConfigFile('SkillKeywords') end)
  local out = {}
  for k in pairs(ed.getDataTable('SkillKeywords')) do out[#out + 1] = k end
  table.sort(out)
  return out
end"""

# The client's order (`hu_game_base.lua` 269790-269850): SkillKeywords.DisplayTips, UnitAttr.SkillDesTips, then
# HyperLink.Content when its Type is SimpleTips or Rule. One answer per key: {table, src, pic}; `pic` is
# SkillKeywords.DisplayPic when it is a non-empty string (the client tests `string.isNilOrEmpty`). A tip answers when it is
# truthy, as in the client, so an empty string is a tip with no text.
_RESOLVE = """function(key)
  for _, n in ipairs({'SkillKeywords', 'UnitAttr', 'HyperLink'}) do pcall(function() ed.ConfigMgr:LoadConfigFile(n) end) end
  local pic = ed.lookupDataTable('SkillKeywords', 'DisplayPic', key)
  if type(pic) ~= 'string' or pic == '' then pic = false end
  local v = ed.lookupDataTable('SkillKeywords', 'DisplayTips', key)
  if v then return {table = 'SkillKeywords.DisplayTips', src = v, pic = pic} end
  v = ed.lookupDataTable('UnitAttr', 'SkillDesTips', key)
  if v then return {table = 'UnitAttr.SkillDesTips', src = v, pic = pic} end
  local h = ed.lookupDataTable('HyperLink', nil, key)
  if h ~= nil and (h.Type == 'SimpleTips' or h.Type == 'Rule') then
    return {table = 'HyperLink.Content', src = h.Content or false, pic = pic}
  end
  return {table = false, src = false, pic = pic}
end"""


def _py(x):
    from gamelab.sim import host
    return host.to_py(x)


def _call(lua, code, *args):
    (out,) = clientlua.call(lua, lua.eval(code), *args)
    return _py(out)


def _plain(row):
    """A row's plain values: Lua `false` (a missing value) becomes None, except the `UnlockByImba` flag."""
    return {k: (bool(v) if k == "UnlockByImba" else (None if v is False else v)) for k, v in row.items()}


def formatted(text, src, got):
    """{"src", "en", "status"} of a skill text the client's formatter returned as `got` for source `src`. A shown status
    whose formatted text still holds a CJK character (a `;` list the client's `T` could not read as one) is `miss`."""
    if not src:
        return {"src": "", "en": "", "status": "empty"}
    _, status = text.tr(src)
    en = str(got) if got else ""
    if status in heroes.SHOWN and (not en or names.CJK.search(en)):
        status = "miss"
    return {"src": src, "en": en, "status": status}


def pack_season(lua):
    """The largest `Stage.SeasonType` (108 today; ASSUMED to be the client's current season)."""
    return int(_call(lua, _PACK_SEASON))


def season_keys(lua):
    """The keys of `UnitSeasonSkill`, sorted."""
    return [int(k) for k in _call(lua, _SEASON_KEYS)]


def hero_skills(lua, text, tid, season):
    """One dict per displayed skill row of hero `tid`: the ROW_FIELDS as they are (Lua nil as None), `name` and `simple`
    (`{"src","en","status"}` through `T`), and `mn` and `ep`, the formatted description with the client in no season
    (`SeasonType_Mn`) and in `season` with EP on. Without `set_env` the formatter would raise or return one fallback
    sentence, so both variants set it first."""
    from gamelab.sim import host
    g = lua.globals()
    mn = int(g.PB_ENUMS[".enumx.SeasonType"].by.SeasonType_Mn)
    fields = lua.table_from(list(ROW_FIELDS) + ["DisplayName", "SimpleDescription", "Description"])
    raw = _call(lua, _ROWS, tid, False, fields)
    rows = []
    for r in raw:
        p = _plain(r)
        rows.append({**{k: p[k] for k in ROW_FIELDS}, "name": heroes._text(lua, text, r["DisplayName"] or ""),
                     "simple": heroes._text(lua, text, r["SimpleDescription"] or ""), "_src": r["Description"] or ""})
    ids = lua.table_from([r["SkillID"] for r in rows])
    for variant, (in_ep, key) in (("mn", (False, mn)), ("ep", (True, season))):
        clientlua.set_env(lua, in_ep, key)
        got = _call(lua, _FORMAT, tid, ids, COLOR)
        for r, t in zip(rows, got):
            r[variant] = formatted(text, r["_src"], t)
    for r in rows:
        del r["_src"]
    return rows


def season_skills(lua, text, tid, keys):
    """{season key: [row]} for the keys of `UnitSeasonSkill` where hero `tid` has display rows (a hero with no season row
    has none). Each row has the ROW_FIELDS, `name`, `simple` and `text`: `ed.formatSkillDescription(T(key, description),
    row, "FFFFFF", nil)` with the client in EP in that season (ASSUMED the client's season panel formats this way)."""
    fields = lua.table_from(list(ROW_FIELDS) + ["DisplayName", "SimpleDescription", "Description"])
    out = {}
    for key in keys:
        clientlua.set_env(lua, True, key)
        rows = []
        for r in _call(lua, _SEASON, tid, fields, COLOR):
            p = _plain(r)
            rows.append({**{k: p[k] for k in ROW_FIELDS}, "name": heroes._text(lua, text, r["DisplayName"] or ""),
                         "simple": heroes._text(lua, text, r["SimpleDescription"] or ""),
                         "text": formatted(text, r["Description"] or "", r["text"])})
        if rows:
            out[key] = rows
    return out


def link_keys(texts):
    """The sorted link keys that occur in the client's formatted `texts` (strings)."""
    return sorted({k for t in texts for k in LINK.findall(t or "")})


def glossary(lua, text, keys):
    """{key: {"kind", "table", "pic", "src", "en", "status"}} for every `SkillKeywords` row and every key in `keys`.
    `kind` is `tip` when a table answered, in the client's order (`table` names it: `SkillKeywords.DisplayTips`,
    `UnitAttr.SkillDesTips`, `HyperLink.Content`), `picture` when none did and the keyword has a `DisplayPic` (the
    client shows the picture alone: `table` None, `src` and `en` empty, status `empty`), and `none` otherwise. `pic` is
    the picture path or None. `DisplayContent` is never read."""
    out = {}
    for key in sorted(set(keys) | set(_call(lua, _KEYWORDS))):
        r = _call(lua, _RESOLVE, key)
        pic = r["pic"] or None
        if r["table"]:
            out[key] = {"kind": "tip", "table": r["table"], "pic": pic, **heroes._text(lua, text, r["src"] or "")}
        else:
            out[key] = {"kind": "picture" if pic else "none", "table": None, "pic": pic,
                        "src": "", "en": "", "status": "empty"}
    return out


def markup_stats(texts, labels):
    """Run `richtext.to_nodes` over `texts`: (unknown tag count, unknown link count, bare sprite count)."""
    unknown = unknown_link = bare = 0
    for t in texts:
        _, s = richtext.to_nodes(t, labels)
        unknown += sum(s["unknown"].values())
        unknown_link += s["unknown_link"]
        bare += s["bare_sprite"]
    return unknown, unknown_link, bare


def fallback(texts):
    """True when there are at least 2 texts and the most common one covers more than half of them: the signature of the
    fixed sentence `GetFormattingSkillDescription` returns for a hero whose `EnableTime` is after the server time
    (`hu_game_common1.lua` 396458-396471). Real heroes repeat a text at most twice in 13 to 22 rows (MEASURED)."""
    if len(texts) < 2:
        return False
    counts = {}
    for t in texts:
        counts[t] = counts.get(t, 0) + 1
    return max(counts.values()) * 2 > len(texts)


_LINK_TEXT = re.compile(r"<link=([^<>]*)>(.*?)</link>", re.S)


def link_words(texts):
    """{key: the words that `texts` most often link to it with}; the numbers that
    some links hold ("150%") are no name of what they lead to."""
    found = {}
    for t in texts:
        for key, inner in _LINK_TEXT.findall(t or ""):
            said = " ".join(re.sub(r"<[^<>]*>", "", inner).split())
            if re.search(r"[^\W\d_]", said):
                n = found.setdefault(key, {})
                n[said] = n.get(said, 0) + 1
    return {key: min(n, key=lambda said: (-n[said], said)) for key, n in found.items()}


def empty_links(texts, labels):
    """The keys of links in `texts` that would show nothing: no inner text once tags are removed, and no label."""
    out = []
    for t in texts:
        for key, inner in _LINK_TEXT.findall(t or ""):
            if not re.sub(r"<[^<>]*>", "", inner).strip() and not labels.get(key):
                out.append(key)
    return out


def _short(t):
    """A stored text: {"en", "status"}; the Chinese source is not kept."""
    return {"en": t["en"], "status": t["status"]}


def hero_doc(rows, season):
    """The cache document of one hero from `hero_skills` rows and `season_skills` rows: the same keys with every text as
    {"en", "status"}. Season keys become strings (JSON)."""
    def one(r):
        out = dict(r)
        for f in ("name", "simple", "mn", "ep", "text"):
            if f in out:
                out[f] = _short(out[f])
        return out
    return {"skills": [one(r) for r in rows], "season": {str(k): [one(r) for r in v] for k, v in season.items()}}


def glossary_doc(entry):
    """The cache document of one glossary entry (`glossary` value) without the Chinese source."""
    return {"kind": entry["kind"], "table": entry["table"], "pic": entry["pic"], "en": entry["en"],
            "status": entry["status"]}


def doc_texts(docs):
    """Every skill text (`en`) of `docs` ({hero id: `hero_doc`}): both variants of each skill row and each season row."""
    out = [r[v]["en"] for d in docs.values() for r in d["skills"] for v in ("mn", "ep")]
    return out + [r["text"]["en"] for d in docs.values() for rs in d["season"].values() for r in rs]


def summarize(docs, gl, n_heroes):
    """(line, details, ok) of the check line over `docs` ({hero id: `hero_doc`}) and the glossary `gl` ({key: entry with
    kind, status and en}); `n_heroes` is the number of heroes in scope. The same function prints the `--count` line and
    the `tools.web check` line, so they cannot differ."""
    rows = [r for d in docs.values() for r in d["skills"]]
    shown_status = heroes.SHOWN
    en_rows = sum(all(r[v]["status"] in shown_status for v in ("mn", "ep")) for r in rows)
    name_ok = sum(r["name"]["status"] in shown_status or r["name"]["status"] == "empty" for r in rows)
    season = [(k, r) for d in docs.values() for k, v in d["season"].items() for r in v]
    season_en = sum(r["text"]["status"] in shown_status for _, r in season)
    season_heroes = sum(bool(d["season"]) for d in docs.values())
    season_keys = sorted({int(k) for k, _ in season})
    fell = sorted(h for h, d in docs.items() if fallback([r["mn"]["en"] for r in d["skills"]])
                  or fallback([r["ep"]["en"] for r in d["skills"]]))
    texts = doc_texts(docs)
    found = link_keys(texts)
    entry = {k: gl.get(k) or {"kind": "none", "status": "empty", "en": ""} for k in found}
    unresolved = [k for k in found if entry[k]["kind"] == "none"]
    tips = [k for k in found if entry[k]["kind"] == "tip"]
    tip_ok = [k for k in tips if entry[k]["status"] in shown_status or entry[k]["status"] == "empty"]
    pics = [k for k in found if entry[k]["kind"] == "picture"]
    labels = {k: (v["en"] if v["status"] in shown_status else "") for k, v in gl.items()
              if v["kind"] != "none" and re.fullmatch(r"[A-Za-z0-9_]+", k)}
    unknown, unknown_link, _ = markup_stats(texts + [v["en"] for v in gl.values() if v["status"] in shown_status],
                                             labels)
    blank = sorted(set(empty_links(texts, labels)))
    season_text = season_keys[0] if len(season_keys) == 1 else season_keys
    line = (f"skills: {en_rows} of {len(rows)} hero skill rows have English text (not translated {len(rows) - en_rows}); "
            f"names {name_ok} of {len(rows)}; season skills {season_en} of {len(season)} ({season_heroes} heroes, "
            f"season {season_text}); fallback text {len(fell)} of {n_heroes} heroes; "
            f"markup: {unknown} unknown tags; links: {len(tips) + len(pics)} of {len(found)} keys resolve as the "
            f"client's popup does (tip text {len(tip_ok)}, picture only {len(pics)}, "
            f"tip not translated {len(tips) - len(tip_ok)})")
    details = ([f"  link key with no tip and no picture: {k}" for k in unresolved[:10]]
               + [f"  fallback text: hero {h} (the server inputs are missing?)" for h in fell[:10]]
               + [f"  link with nothing to show: {k}" for k in blank[:10]])
    ok = not (unknown or unknown_link or unresolved or fell or blank or season_en != len(season)
              or name_ok != len(rows) or len(docs) != n_heroes)
    return line, details, ok


def count():
    """Build everything for every hero and print the check line. Returns the exit code."""
    table = names.load_table()
    if table is None:
        print("no language table in the work folder")
        return 1
    lua, ignored, _ = clientlua.open_text_runtime(table)
    text = names.Text(table, ignored)
    hs = heroes.hero_rows(lua)
    season = pack_season(lua)
    keys = season_keys(lua)
    docs = {}
    for h in hs:
        docs[h["id"]] = hero_doc(hero_skills(lua, text, h["id"], season), season_skills(lua, text, h["id"], keys))
    gl = {k: glossary_doc(v) for k, v in glossary(lua, text, link_keys(doc_texts(docs))).items()}
    line, details, ok = summarize(docs, gl, len(hs))
    print(line)
    for t in details:
        print(t)
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gamelab.web.skills", description="Hero skills and the glossary")
    ap.add_argument("--count", action="store_true", help="build for every hero and print the counts")
    args = ap.parse_args(argv)
    if not args.count:
        ap.print_help()
        return 2
    return count()


if __name__ == "__main__":
    sys.exit(main())
