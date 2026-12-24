"""English text for the game's Chinese config strings: the client's own text rules, applied offline (WEB-1).

Why: the decoded pack holds Chinese source text (`Unit.DisplayName`, `Fairy.DisplayName`, ...). The client shows
English by looking the Chinese string up in the downloaded language table, and shows the string itself when it
finds nothing. These rules reproduce that, so a page or a share card can name an enemy in English.

Rules (each with how it was found):
- R1, exact. `T(key, text)` ignores its key, looks the Chinese source string up in the language table and falls back
  to the string itself (READ IN CODE `WORK/decompiled/hu_Framework_Init.lua` 17467-17582). The table key is XXH64
  seed 0 of the UTF-8 text (`gamelab.langdb.translate`; MEASURED for 163,362 keys, LD-14; that it holds for every
  input is ASSUMED).
- R2, the client's ignore list, used here as OUR classification. `ed.setLanguageDb` hands 7 strings to
  `CommonUtils.SetLanguageLocalizationIgnored` when `ed.isUseNativeConfig()` is true (READ IN CODE same file
  17100-17180). That joins the list into one Regex (0x4F08EAC); `IsTextIgnoreLocalization` (0x4F09028) is
  `Regex.IsMatch`, so "contains" is right. Its only callers are the Lua wrapper and `Localization.Awake`
  (0x470b608, prefab texts), which checks the list before `igame_getText` (READ IN CODE, REA,
  IPA UnityFramework). No decompiled Lua calls it and the Lua `T` does not use it, so the client has no such rule
  for config text. We call a string a placeholder when it has no exact hit and contains an ignore entry (ASSUMED
  that these are untranslated design text). `ignored()` captures the list from the game's own Lua at run time, so
  no game text is committed. MEASURED (hot-update pack 59d277f3558a9b98, 1 run): 7 strings.
- R3, `;` lists. The 4 Chapter banner strings hold several Chinese parts joined by `;`; 8 of 8 CJK parts translate
  after a split (MEASURED, 1 run).
- R4, the gender key (WEB-4). A config row with `Gender` true is not looked up by its Chinese text. The client
  first rewrites the text with `ed.applyGenderMultilanguage(text, gender, GenderLocal.Avatar)` and then calls `_T`
  (READ IN CODE `WORK/decompiled/hu_game_base.lua` 43668-43680, 43760-43897). The rewrite, in the client's order:
  (1) every `<key:keyGenderX>` becomes `<key:maleX>` or `<key:femaleX>` and nothing is appended; else (2) a
  `<key:dialogN>` at the very end of the text becomes `<key:male_dialogN>`; else (3) `<key:male>` (or `female`) is
  appended. An avatar with no gender maps to male. The table key is the rewritten text; there is no plain-key
  fallback and no `;` split. `gender_key` is that rewrite and `Text.tr(cn, gender=)` the lookup. It covers the tables read through
  `applyGenderMultilanguage` (dialogue text and choices, quest line names and step texts, `TextDes` pages); `ItemStory`
  content has its own, narrower rule (append only, `rewrite=False`). Checked against
  the client's own function in the host by `python -m gamelab.web.clientlua --selftest` (MEASURED, see its output).
- Still open, not handled here: EquipSuit.Description, Chapter.ChapterOrder, SkillKeywords.DisplayContent.

lupa and the engine host are imported only inside `ignored()` and `config_strings()`, so the rest of the module
loads on a bare runner. This module sits outside `gamelab/sim/` on purpose: the simulator's files are part of every
battle key.
"""
import re
from pathlib import Path

from gamelab.langdb import parse, translate

LANG_FILE = "android/device-files/files-data/Config/AutoGenConfigBytes/LanguageDbEN.bytes"

# CJK source text: Han (extension A, unified, compatibility), kana (with extensions and halfwidth), hangul
# (jamo, compatibility jamo, syllables, extensions) and CJK punctuation U+3000-303F. `en()` never returns one.
CJK = re.compile("[\u3000-\u303f\u3040-\u30ff\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
                 "\u1100-\u11ff\u3130-\u318f\uac00-\ud7ff\uff66-\uff9f]")

GENDER_TAGS = ("male", "female")
_KEY_GENDER = re.compile(r"<key:keyGender([^>]*)>")
_KEY_DIALOG = re.compile(r"<key:(dialog[A-Za-z0-9_]*)>\Z")

STATUSES = ("empty", "plain", "en", "split", "placeholder", "miss")


def gender_key(cn, tag, rewrite=True):
    """The language-table key of a gendered text: the client's `ed.applyGenderMultilanguage` rewrite (R4). `tag` is
    "male" or "female" (`ValueError` otherwise, even for an empty text). None or "" gives "" (no key is built); a
    non-string raises `TypeError`. With `rewrite=False` the key is only `<key:tag>` appended: the rule of
    `ItemStory` content (READ IN CODE `hu_game_common2.lua` 57058-57092, `GetStoryContent`), which has no
    `keyGender` and no dialog form."""
    if tag not in GENDER_TAGS:
        raise ValueError(f"gender tag must be one of {GENDER_TAGS}, got {tag!r}")
    if cn is None or cn == "":
        return ""
    if not isinstance(cn, str):
        raise TypeError(f"expected str or None, got {type(cn).__name__}")
    if not rewrite:
        return f"{cn}<key:{tag}>"
    out, n = _KEY_GENDER.subn(lambda m: f"<key:{tag}{m.group(1)}>", cn)
    if n:
        return out
    out, n = _KEY_DIALOG.subn(lambda m: f"<key:{tag}_{m.group(1)}>", cn)
    if n:
        return out
    return f"{cn}<key:{tag}>"


def lang_path(work=None):
    """The English language table: the work folder's copy (`work`, else GAMELAB_WORK_DIR), else the main work
    folder's (`afk-work/` beside the checkout). The first that exists, else the work folder's path."""
    from gamelab import paths
    first = (Path(work) if work is not None else paths.work_dir()) / LANG_FILE
    if first.is_file():
        return first
    second = paths.main_checkout().parent / paths.WORK_DIR_NAME / LANG_FILE
    return second if second.is_file() else first


def load_table(path=None):
    """{key: text} from the language file, or None when it is missing. A damaged file raises `LangDbError`."""
    path = Path(path) if path is not None else lang_path()
    if not path.is_file():
        return None
    return parse(path.read_bytes())


_CAPTURE = """function()
  if not (ed and ed.setLanguageDb) then return nil end
  local had_cu = CommonUtils
  local old_use, old_set = ed.isUseNativeConfig, nil
  if had_cu then old_set = CommonUtils.SetLanguageLocalizationIgnored else CommonUtils = {} end
  local got
  ed.isUseNativeConfig = function() return true end
  CommonUtils.SetLanguageLocalizationIgnored = function(list) got = list end
  local ok = pcall(ed.setLanguageDb, 'LanguageDbEN')
  ed.isUseNativeConfig = old_use
  if had_cu then CommonUtils.SetLanguageLocalizationIgnored = old_set else CommonUtils = nil end
  if type(got) ~= 'table' then return nil end
  local out = {}
  for i = 1, #got do out[i] = got[i] end
  return out
end"""


def ignored(lua=None):
    """The client's ignore list as a tuple of strings, captured from its own `ed.setLanguageDb` (R2). `lua` is a
    runtime made for this call (`host.new_runtime()` then `host.load`; made here when None). `()` when
    `ed.setLanguageDb` is absent or nothing was handed over. Both globals it replaces are restored."""
    if lua is None:
        from gamelab.sim import host
        lua = host.new_runtime()
        host.load(lua)
    got = lua.eval(_CAPTURE)()
    if got is None:
        return ()
    return tuple(str(v) for _, v in sorted(got.items()))


class Text:
    """Chinese source string -> English text by rules R1 to R3. `table` is {key: text} or None."""

    def __init__(self, table, ignored=()):
        self.table = table
        self.ignored = tuple(ignored)

    def _hit(self, cn):
        return translate(self.table, cn) if self.table else None

    def tr(self, cn, gender=None, rewrite=True):
        """(text, status). With `gender` "male" or "female" (R4) the order is empty, plain, placeholder, then an exact
        hit on `gender_key(cn, gender)` gives en, else miss: no plain-key fallback and no `;` split (the client has
        none). `rewrite=False` appends the key only (the `ItemStory` rule, see `gender_key`). Without `gender`: the ignore list is checked first, then the exact hit. Status: empty (None or ""), plain (no
        CJK character), placeholder (holds an ignore-list string: our classification, ASSUMED), en (exact hit),
        split (every CJK part of a `;` list translated), miss. `text` is the translation for en and split, and the
        source string, as the client shows it, for placeholder and miss."""
        if gender is not None and gender not in GENDER_TAGS:
            raise ValueError(f"gender must be one of {GENDER_TAGS} or None, got {gender!r}")
        if cn is None or cn == "":
            return "", "empty"
        if not isinstance(cn, str):
            raise TypeError(f"expected str or None, got {type(cn).__name__}")
        if not CJK.search(cn):
            return cn, "plain"
        if any(i and i in cn for i in self.ignored):
            return cn, "placeholder"
        if gender is not None:
            hit = self._hit(gender_key(cn, gender, rewrite))
            return (hit, "en") if hit is not None else (cn, "miss")
        hit = self._hit(cn)
        if hit is not None:
            return hit, "en"
        if ";" in cn:
            out = []
            for part in cn.split(";"):
                if CJK.search(part):
                    part = self._hit(part)
                    if part is None:
                        return cn, "miss"
                out.append(part)
            return ";".join(out), "split"
        return cn, "miss"

    def en(self, cn, fallback=""):
        """English text, or `fallback` when the string is empty, a placeholder, a miss, or the result would still
        hold a CJK character. Never returns a string with a CJK character (unless the fallback does)."""
        text, status = self.tr(cn)
        if status in ("empty", "placeholder", "miss") or CJK.search(text):
            return fallback
        return text


def config_strings(lua, table):
    """[(field, string)] for every string at any depth up to 8 in the config table `table`, loaded with
    `ed.ConfigMgr:LoadConfigFile`; the field is the nearest string key above the value (the row id when none).
    Sorted. `LookupError` when the table does not load: `pcall` hides load errors, so an empty result is not
    "no strings". Sub-folder names such as `Skill/Skill_1` load (MEASURED)."""
    walk = lua.eval("""function(n)
      pcall(function() ed.ConfigMgr:LoadConfigFile(n) end)
      local root = ed.getDataTable(n)
      if type(root) ~= 'table' or next(root) == nil then return nil end
      local out = {}
      local function go(v, field, d)
        if type(v) == 'string' then out[#out + 1] = {field, v}
        elseif type(v) == 'table' and d < 8 then
          for k, x in pairs(v) do go(x, type(k) == 'string' and k or field, d + 1) end
        end
      end
      go(root, '', 0)
      return out
    end""")
    rows = walk(table)
    if rows is None:
        raise LookupError(f"config table {table!r} did not load")
    return sorted((str(r[1]), str(r[2])) for r in rows.values())
