"""The client's own text and environment inside a build runtime (WEB-2).

Why: the site must show what the client shows. The client's `T(key, text)` reads the language table through the
reader that `ed.setLanguageDb(name)` stores, which is whatever `ed.reloadConfig(name)` returned (READ IN CODE
`WORK/decompiled/hu_Framework_Init.lua` 17092-17180, 17229-17262, 17466-17582). This module installs a reader on
our table through that same door, so `T`, `_T` and the skill formatter run unchanged and answer in English. Nothing
replaces `T`.

Order matters: `names.ignored(lua)` calls `ed.setLanguageDb` itself and resets the reader (MEASURED), so
`open_text_runtime` captures the ignore list first and installs the text after.

Only for runtimes that read stats and text. A runtime that plays a battle gets none of this (plan, "Not this").

lupa and the engine host are imported only inside functions, so the module loads on a bare runner.
"""
import argparse
import sys

DISPLAY_TIME = 4102444800  # 2100-01-01 UTC: a fixed far time, so `EnableToDisplay` is true and no wall clock is read


class ClientError(RuntimeError):
    """The client's code did not behave as the build needs, or logged an error during a call."""


_INSTALL = """function(lookup)
  if not (ed and ed.setLanguageDb) then return 'no ed.setLanguageDb' end
  if not ed.reloadConfig then return 'no ed.reloadConfig' end
  local old = ed.reloadConfig
  ed.reloadConfig = function(name) return { ByID = function(text) return lookup(text) end } end
  local ok, err = pcall(ed.setLanguageDb, 'LanguageDbEN')
  ed.reloadConfig = old
  if not ok then return tostring(err) end
  return nil
end"""

_CALL = """function(fn, ...)
  local before = #LOGS
  local r = table.pack(pcall(fn, ...))
  r.before = before
  return r
end"""


def install_text(lua, table):
    """Install `table` ({key: text}, or None for no install) as the client's language table through
    `ed.setLanguageDb`. Returns a counter {"calls", "hits"} that the reader updates. `ClientError` when the globals
    are missing, `ed.setLanguageDb` raises, or `T` does not read the installed table. `ed.reloadConfig` is restored
    on every exit path."""
    counter = {"calls": 0, "hits": 0}
    if table is None:
        return counter
    from gamelab.langdb import translate

    def lookup(text):
        counter["calls"] += 1
        if not isinstance(text, str):
            return None
        english = translate(table, text)
        if english is None:
            return None
        counter["hits"] += 1
        return lua.table_from({"TEXT": english})

    err = lua.eval(_INSTALL)(lookup)
    if err is not None:
        raise ClientError(f"cannot install the language table: {err}")
    if lua.eval("T") is None:
        raise ClientError("the client has no T")
    lua.eval("T")("probe", "probe")
    if counter["calls"] < 1:
        raise ClientError("the client's T does not read the installed table")
    counter["calls"] = counter["hits"] = 0
    return counter


def set_env(lua, in_ep, season, now=DISPLAY_TIME):
    """Give the client the three inputs it reads from the server: `ed.isClientInEp`, `ed.getClientSeasonType` and
    `ed.getServerTime` (nil in the host, MEASURED)."""
    lua.eval("function(a, b, c) ed.isClientInEp = function() return a end; "
             "ed.getClientSeasonType = function() return b end; "
             "ed.getServerTime = function() return c end end")(bool(in_ep), season, now)


def call(lua, fn, *args):
    """Run Lua function `fn` under `pcall` and return its results as a tuple. `ClientError` on a Lua error, or when
    `LOGS` gained a line starting with `E` or `A` during the call (a `C` line, a client error that the host already
    reclassified, does not count; lines logged before the call do not count)."""
    r = lua.eval(_CALL)(fn, *args)
    logs = lua.globals().LOGS
    new = [str(logs[i]) for i in range(int(r.before) + 1, len(logs) + 1)]
    bad = [line for line in new if line[:1] in ("E", "A")]
    if r[1] is not True:
        raise ClientError(f"Lua error: {r[2]}")
    if bad:
        raise ClientError(f"the client logged an error: {bad[0][:200]}")
    return tuple(r[i] for i in range(2, int(r.n) + 1))


def open_text_runtime(table):
    """(lua, ignored, counter): a loaded runtime whose `T` reads `table`. The ignore list is captured first
    (`names.ignored` resets the reader), then the text is installed."""
    from gamelab import names
    from gamelab.sim import host
    lua = host.new_runtime()
    host.load(lua)
    ignored = names.ignored(lua)
    return lua, ignored, install_text(lua, table)


_GENDER = """function(cn, tag)
  local g = tag == 'female' and enum.AvatarGender.Female or enum.AvatarGender.Male
  local key = ed.applyGenderMultilanguage(cn, g, enum.GenderLocal.Avatar)
  return key, _T(key)
end"""

_GENDER_ROWS = """function(name)
  pcall(function() ed.ConfigMgr:LoadConfigFile(name) end)
  local root = ed.getDataTable(name)
  if type(root) ~= 'table' then return nil end
  local ids = {}
  for id in pairs(root) do ids[#ids + 1] = id end
  table.sort(ids)
  local out = {}
  for _, id in ipairs(ids) do
    local row = root[id]
    if type(row) == 'table' and row.Gender and type(row.Text) == 'string' and row.Text ~= '' then
      out[#out + 1] = row.Text
    end
  end
  return out
end"""

DIALOGUE_DIR = "igame/Config/DialogueText"


def gender_pair(lua, cn, tag):
    """(key, text) for a gendered text: the client's own `ed.applyGenderMultilanguage(cn, gender, GenderLocal.Avatar)`
    (R4: the rewrite that builds the table key), then `_T` of that key. `tag` is "male" or "female". `ClientError`
    when the client lacks either function, or on a Lua error or logged error (`call`)."""
    if tag not in ("male", "female"):
        raise ValueError(f"gender tag must be male or female, got {tag!r}")
    if lua.eval("ed and ed.applyGenderMultilanguage") is None:
        raise ClientError("the client has no ed.applyGenderMultilanguage")
    if lua.eval("_T") is None:
        raise ClientError("the client has no _T")
    key, text = call(lua, lua.eval(_GENDER), cn, tag)
    return str(key), str(text)


def gender_text(lua, cn, tag):
    """The text the client shows for the gendered config string `cn` (R4): `gender_pair(...)[1]`."""
    return gender_pair(lua, cn, tag)[1]


FIELDS = ("DisplayName", "DisplayTitle", "Description")


def selftest(table=None):
    """Compare the client's `T` with `names.Text.tr` on the three text fields of every `Unit` row. Returns
    (total, en, kept, mismatches)."""
    from gamelab import names
    if table is None:
        table = names.load_table()
        if table is None:
            raise ClientError("no language table in the work folder")
    lua, ignored, _ = open_text_runtime(table)
    text = names.Text(table, ignored)
    strings = [(f, s) for f, s in names.config_strings(lua, "Unit") if f in FIELDS]
    tfn = lua.eval("T")
    total = en = kept = 0
    bad = []
    for field, s in strings:
        want, status = text.tr(s)
        got = tfn("k", s)
        total += 1
        if status in ("en", "split"):
            en += 1
        else:
            kept += 1
        if got != want:
            bad.append((field, status))
    return total, en, kept, bad


def gender_selftest(table=None):
    """Check R4 over every `DialogueText` row with `Gender` true and a non-empty text, for both genders. Returns
    {"calls", "key_same", "t_same", "causes": {cause: calls}, "cause_texts": {cause: set of source texts},
    "left_key", "left_cjk"}: the client's key against
    `names.gender_key`, and the client's `_T` of that key against `names.Text.tr(cn, gender)`; `left_key` and
    `left_cjk` count client results that still hold `<key:` or a CJK character."""
    from gamelab import names
    if table is None:
        table = names.load_table()
        if table is None:
            raise ClientError("no language table in the work folder")
    lua, ignored, _ = open_text_runtime(table)
    text = names.Text(table, ignored)
    from gamelab import paths
    files = sorted((paths.work_dir() / DIALOGUE_DIR).glob("*.luae"))
    if not files:
        raise ClientError(f"no dialogue config files in {DIALOGUE_DIR}")
    walk = lua.eval(_GENDER_ROWS)
    texts = []
    for f in files:
        rows = call(lua, walk, "DialogueText/" + f.stem)[0]
        if rows is None:
            raise ClientError(f"the dialogue config {f.stem} did not load")
        texts.extend(str(rows[i]) for i in range(1, len(rows) + 1))
    out = {"calls": 0, "key_same": 0, "t_same": 0, "causes": {}, "cause_texts": {}, "left_key": 0, "left_cjk": 0}
    for cn in texts:
        for tag in names.GENDER_TAGS:
            key, got = gender_pair(lua, cn, tag)
            want, status = text.tr(cn, tag)
            out["calls"] += 1
            out["key_same"] += key == names.gender_key(cn, tag)
            out["left_key"] += "<key:" in got
            out["left_cjk"] += bool(names.CJK.search(got))
            if got == want:
                out["t_same"] += 1
                continue
            if status == "placeholder":
                cause = "placeholder (the client has no ignore rule)"
            elif "<key:" in want:
                cause = "table text holds a <key:> token that T rewrites"
            elif status == "plain" and text._hit(names.gender_key(cn, tag)) is not None:
                cause = ("no CJK character in the source, gender key in the table (tr() checks plain before "
                         "the key; the client does not)")
            elif "<key:" in cn:
                cause = "source text holds a <key:> token that T rewrites"
            else:
                cause = f"other ({status})"
            out["causes"][cause] = out["causes"].get(cause, 0) + 1
            out["cause_texts"].setdefault(cause, set()).add(cn)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if not args.selftest:
        ap.print_help()
        return 2
    total, en, kept, bad = selftest()
    same = total - len(bad)
    print(f"client T equals gamelab.names: {same} of {total} Unit strings (en {en}, source text kept {kept})")
    for field, status in bad[:10]:
        print(f"  mismatch: {field} ({status})")
    g = gender_selftest()
    print(f"client gender key equals gamelab.names: {g['key_same']} of {g['calls']}")
    pct = 100.0 * g["t_same"] / g["calls"] if g["calls"] else 0.0
    print(f"client _T of the key equals gamelab.names: {g['t_same']} of {g['calls']} ({pct:.2f}%); "
          f"results left with <key: {g['left_key']}, with CJK {g['left_cjk']}")
    for cause, n in sorted(g["causes"].items()):
        print(f"  mismatch cause: {cause}: {n} calls, {len(g['cause_texts'][cause])} texts")
    ok = not bad and g["key_same"] == g["calls"] and g["calls"] > 0 and pct >= 99.0
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
