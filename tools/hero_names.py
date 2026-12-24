"""Build WORK/hero_names.json ({"<tid>": "<English name>"}) and WORK/artifact_names.json from the game's own tables.

Why: the share card (tools/share_image.py) labels heroes with `Unit.DisplayName`, which is Chinese in the decoded
`igame.pkg`; the English names are downloaded content (OPT-11, LD-14). This tool reads only the game's files (never
third-party lists or memory).

0. Primary, when present: the client's downloaded English language table (`gamelab.langdb`, pulled from the device
   into WORK/android/device-files/, LD-14). `DisplayName` is the Chinese source string and the table is keyed by its
   hash, so each name is one lookup. Applied to player heroes, camp pets (the units of `CampPet`, and every unit with
   the same codename, e.g. the UnitType-4 copy of a pet) and Artifacts (`Fairy`, keyed by FairyID, written to
   artifact_names.json; the English UI's Artifacts, "... Spell", are its FairyType-1 rows, ASSUMED from the names).
   Without the table, the two sources below name what they can, and they still fill any hero it leaves unnamed:

1. Voice paths, `EventpathHeroVo` (READ IN CODE: rows keyed by hero tid; every `*_Path` field is an FMOD event
   `event:/VO/EN/DialogueCharacter/<folder>/...`). The folder is the hero's English name for most heroes (some
   heroes' folder differs from their codename), but for others it is just the codename (`Unit.Name`). Rule: a row must
   use exactly one folder; the folder must differ (case ignored) from the unit's own codename and must not be the
   codename of any other unit (which would be a reused voice set, not a name); and no other hero may get the same
   folder. Rows that fail any test are left unnamed.
2. Loading tips, the tables with both a `CN` and an `EN` text column (`LoadingTips`, `LoadingTipsLogin`;
   READ IN CODE: header tables list one column per language). A tip whose CN text holds a hero's `DisplayName`
   pairs with the EN text of the same row. Candidates are the capitalised words of the EN text, keeping only the
   last word of a run of capitalised words (English puts the title first: "King X", "General Y"), dropping the
   first word of a sentence, the possessive `'s`, and the stressed title of the tip (the topic) unless the CN title
   itself holds the DisplayName. A candidate must appear in the EN text of every tip whose CN text names the hero
   and in no other tip, must not be another hero's voice name or codename, and must be the only candidate left.
   A DisplayName shorter than two characters is not searched (one character matches ordinary words), and a match
   inside a longer DisplayName of another hero does not count.

When both sources name a hero they must agree (case ignored); a disagreement is reported and neither is used.

Output: an existing hero_names.json entry with a different value is kept unless `--force` (it may be a hand fix).
The written file is a derived file in the work folder (data policy), never committed.

Usage:
    .venv/bin/python -m tools.hero_names [--out PATH] [--lang PATH] [--force] [--dry-run]
"""
import argparse
import json
import re
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.names import LANG_FILE  # noqa: E402

VO_FOLDER = re.compile(r"event:/VO/EN/DialogueCharacter/([^/]+)/")
TAG = re.compile(r"<[^>]+>")
STRESS = re.compile(r'^\s*<style="stress">(.*?)</style>(.*)$', re.S)
RUN = re.compile(r"[A-Z][\w'’\-]*(?:[ ]+[A-Z][\w'’\-]*)*")
SENTENCE_END = set(".!?:;—–\"“”«»")
TIP_TABLES = ("LoadingTips", "LoadingTipsLogin")


# ---- pure rules (tests/test_hero_names.py) ----

def player_heroes(units):
    """{tid: (codename, DisplayName)} for the units a player can own: UnitType 1 and Enable true (READ IN CODE:
    `Unit` rows; the disabled UnitType-1 rows have no voice set)."""
    return {int(r["ID"]): (str(r.get("Name") or ""), str(r.get("DisplayName") or ""))
            for r in units if r.get("UnitType") == 1 and r.get("Enable") is True}


def pretty(folder):
    """'mrs.zorbo' -> 'Mrs. Zorbo', 'pim&pom' -> 'Pim & Pom'.

    ASSUMED: the folder's spelling is the display name's up to case and spacing; word breaks or inner capitals the
    folder lacks are not recovered."""
    s = re.sub(r"\s*&\s*", " & ", folder.replace(".", ". ")).split()
    return " ".join(w[:1].upper() + w[1:] for w in s)


def voice_names(heroes, vo_rows, codenames):
    """{tid: name} from voice folders, and {tid: reason} for the heroes left out. `codenames`: every Unit.Name."""
    codes = {c.lower() for c in codenames}
    found, skipped = {}, {}
    for r in vo_rows:
        tid = int(r.get("ID", 0))
        if tid not in heroes:
            continue
        folders = {m.group(1) for v in r.values() if isinstance(v, str) for m in [VO_FOLDER.match(v)] if m}
        if not folders:
            skipped[tid] = "no voice folder"
        elif len({f.lower() for f in folders}) > 1:
            skipped[tid] = "several folders"
        else:
            f = min(folders)  # deterministic if a row spells one folder in two cases
            if f.lower() == heroes[tid][0].lower():
                skipped[tid] = "folder is the codename"
            elif f.lower() in codes:
                skipped[tid] = "folder is another unit's codename"
            else:
                found[tid] = f
    by = {}
    for tid, f in found.items():
        by.setdefault(f.lower(), []).append(tid)
    for tids in by.values():
        if len(tids) > 1:
            for t in tids:
                skipped[t] = "folder shared with another hero"
                found.pop(t)
    return {t: pretty(f) for t, f in found.items()}, skipped


def _split(text):
    """(title, body) of a tip with its tags removed; the title is the leading stressed segment, if any."""
    m = STRESS.match(text or "")
    if m:
        return TAG.sub("", m.group(1)), TAG.sub("", m.group(2))
    return "", TAG.sub("", text or "")


def candidates(text, heading=False):
    """Name-like words of an EN text: the last word of each capitalised run, a sentence's first word dropped (not in
    a `heading`, the tip's stressed title, which is a name or term on its own)."""
    out = set()
    for m in RUN.finditer(text):
        words = m.group(0).split()
        before = text[:m.start()].rstrip()
        if not heading and (not before or before[-1] in SENTENCE_END):
            words = words[1:]
        if words:
            w = re.sub(r"['’]s$", "", words[-1])
            if len(w) >= 3:
                out.add(w)
    return out


def _names_hero(cn, dn, longer):
    # shortcut: plain substring test, so a short DisplayName inside an unrelated CN word would still match.
    for other in longer:
        cn = cn.replace(other, "")
    return dn in cn


def tip_names(heroes, tips, excluded):
    """{tid: name} from CN/EN tip pairs, and {tid: sorted candidates} where more than one (or none) survived.
    `tips`: [(cn, en)]; `excluded`: {tid: set of lowercased words that belong to other heroes}."""
    parsed = [(_split(cn), _split(en)) for cn, en in tips if isinstance(cn, str) and isinstance(en, str)]
    every = [candidates(et, True) | candidates(eb) for _, (et, eb) in parsed]
    found, ambiguous = {}, {}
    names = {dn for _, dn in heroes.values()}
    for tid, (_, dn) in sorted(heroes.items()):
        if len(dn) < 2:
            continue
        longer = sorted((n for n in names if dn in n and n != dn), key=len, reverse=True)
        sets, hit = [], []
        for ((ct, cb), (et, eb)), words in zip(parsed, every):
            in_title, in_body = _names_hero(ct, dn, longer), _names_hero(cb, dn, longer)
            hit.append(in_title or in_body)
            if in_title or in_body:
                sets.append(candidates(eb) | (candidates(et, True) if in_title else set()))
        if not sets:
            continue
        cand = set.intersection(*sets)
        cand = {w for w in cand if all((w in words) == h for words, h in zip(every, hit))}
        cand = {w for w in cand if w.lower() not in excluded.get(tid, set())}
        if len(cand) == 1:
            found[tid] = cand.pop()
        else:
            ambiguous[tid] = sorted(cand)
    return found, ambiguous


def merge(voice, tips):
    """{tid: (name, source)} and [(tid, voice name, tip name)] conflicts; a tip name given to two heroes is dropped."""
    out, conflicts = {t: (n, "voice") for t, n in voice.items()}, []
    by = {}
    for t, n in tips.items():
        by.setdefault(n.lower(), []).append(t)
    for t, n in tips.items():
        if len(by[n.lower()]) > 1:
            continue
        if t in out:
            if out[t][0].lower() == n.lower():
                out[t] = (out[t][0], "voice+tips")
            else:
                conflicts.append((t, out.pop(t)[0], n))
        else:
            out[t] = (n, "tips")
    return out, conflicts


def apply(existing, names, force=False):
    """The file's new content and [(tid, kept value, ours)] for entries we left alone."""
    out, kept = dict(existing), []
    for tid, name in names.items():
        k = str(tid)
        if k in out and out[k] != name and not force:
            kept.append((k, out[k], name))
        else:
            out[k] = name
    def order(kv):
        return (0, int(kv[0]), "") if kv[0].isdigit() else (1, 0, kv[0])
    return dict(sorted(out.items(), key=order)), kept


def pet_units(units, camp_pets):
    """{tid: (codename, DisplayName)} for the camp pets: `CampPet` unit and sub-unit IDs, plus every unit sharing
    a codename with one of them (the battle copies, UnitType 4)."""
    by_id = {int(r["ID"]): r for r in units}
    ids = {int(r.get(f) or 0) for r in camp_pets for f in ("CampPetUnitID", "CampPetSubUnitID")} - {0}
    codes = {str(by_id[i].get("Name")) for i in ids if i in by_id}
    ids |= {int(r["ID"]) for r in units if r.get("Name") and str(r.get("Name")) in codes}
    return {i: (str(by_id[i].get("Name") or ""), str(by_id[i].get("DisplayName") or "")) for i in sorted(ids)
            if i in by_id}


def lang_names(table, named):
    """{id: English} for {id: (codename, DisplayName)} through a language table ({key: text}, gamelab.langdb)."""
    from gamelab.langdb import translate
    out = {}
    for i, (_, dn) in named.items():
        en = translate(table, dn)
        if en:
            out[i] = en
    return out


def other_units(units, claimed):
    """{tid: (codename, DisplayName)} for every Unit row with a DisplayName that is not in `claimed` (the heroes and
    pets): enemies and the rest, named through the language table so a stage's enemy lineup reads in English
    (WEB-1)."""
    return {int(r["ID"]): (str(r.get("Name") or ""), str(r.get("DisplayName") or ""))
            for r in units if r.get("DisplayName") and int(r["ID"]) not in claimed}


def combine(lang, fallback):
    """{tid: (name, source)}: the language table's name first, the voice/tip name where the table has none; and
    the agreement count where both name a hero (case ignored)."""
    out = {t: (n, "lang") for t, n in lang.items()}
    both = [t for t in fallback if t in lang]
    for t, (n, src) in fallback.items():
        out.setdefault(t, (n, src))
    agree = [t for t in both if lang[t].lower() == fallback[t][0].lower()]
    return out, agree, sorted(set(both) - set(agree))


# ---- reading the pack ----

def read_tables():
    """(Unit rows, EventpathHeroVo rows, [(CN, EN)]) from the decoded pack, through the game's own ConfigMgr."""
    from gamelab.sim import host
    lua = host.new_runtime()
    host.load(lua)
    rows = lua.eval("""function(n)
      pcall(function() ed.ConfigMgr:LoadConfigFile(n) end)
      local out = {}
      local function walk(v, d)  -- rows are under their ID, or under a group then an index (LoadingTips)
        if type(v) ~= 'table' or d > 2 then return end
        if v.ID ~= nil or v.CN ~= nil or v.FairyID ~= nil or v.CampPetUnitID ~= nil then
          local r = {} for k, x in pairs(v) do if type(x) ~= 'table' then r[k] = x end end
          out[#out + 1] = r
        else for _, x in pairs(v) do walk(x, d + 1) end end
      end
      walk(ed.getDataTable(n) or {}, 0)
      return out end""")

    def py(n):
        return [dict(r.items()) for r in rows(n).values()]
    tips = [(r.get("CN"), r.get("EN")) for t in TIP_TABLES for r in py(t)]
    units, vo = py("Unit"), py("EventpathHeroVo")
    if not units or not vo:  # LoadConfigFile errors are swallowed by pcall: an empty table means it did not load
        raise SystemExit(f"hero_names: Unit ({len(units)} rows) or EventpathHeroVo ({len(vo)} rows) did not load")
    return units, vo, tips, py("CampPet"), py("Fairy")


def read_lang(path):
    """{key: text} from a LanguageDbEN.bytes, or None when the file is not there."""
    from gamelab.langdb import parse
    return parse(path.read_bytes()) if path.is_file() else None


def build(units, vo_rows, tips):
    heroes = player_heroes(units)
    codenames = [str(r.get("Name")) for r in units if r.get("Name")]
    voice, skipped = voice_names(heroes, vo_rows, codenames)
    taken = {n.lower() for n in voice.values()} | {c.lower() for c, _ in heroes.values()}
    excluded = {t: taken - {voice.get(t, "").lower(), heroes[t][0].lower()} for t in heroes}
    tips_found, ambiguous = tip_names(heroes, tips, excluded)
    names, conflicts = merge(voice, tips_found)
    both = [t for t in tips_found if t in voice]
    agree = sum(1 for t in both if voice[t].lower() == tips_found[t].lower())
    # recall check: where tips left several candidates, how often the voice name is among them
    amb_with_voice = [t for t in ambiguous if t in voice]
    amb_hit = sum(1 for t in amb_with_voice if voice[t].lower() in {w.lower() for w in ambiguous[t]})
    stats = {"heroes": len(heroes), "voice": len(voice), "tips": len(tips_found), "both": len(both),
             "agree": agree, "conflicts": len(conflicts), "named": len(names),
             "voice_skipped": {r: sum(1 for v in skipped.values() if v == r) for r in sorted(set(skipped.values()))},
             "tips_ambiguous": len(ambiguous),
             "tips_ambiguous_with_voice_name_among": f"{amb_hit} of {len(amb_with_voice)}"}
    return names, conflicts, stats


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, help="default: WORK/hero_names.json")
    ap.add_argument("--lang", type=Path, help="default: WORK/" + LANG_FILE)
    ap.add_argument("--force", action="store_true", help="replace existing entries that differ")
    ap.add_argument("--dry-run", action="store_true", help="print, do not write")
    args = ap.parse_args(argv)
    from gamelab.paths import ensure_outside_repo, work_dir
    out = ensure_outside_repo(args.out or work_dir() / "hero_names.json")
    units, vo, tips, camp_pets, fairies = read_tables()
    names, conflicts, stats = build(units, vo, tips)
    for k, v in stats.items():
        print(f"{k}: {v}")
    for tid, v, t in conflicts:
        print(f"conflict {tid}: voice {v!r} vs tips {t!r} (neither used)")
    if args.lang and not args.lang.is_file():
        raise SystemExit(f"hero_names: --lang {args.lang} not found")
    table = read_lang(args.lang or work_dir() / LANG_FILE)
    artifacts = {}
    if table is None:
        print(f"no language table at {args.lang or work_dir() / LANG_FILE}: voice and tip names only")
    else:
        heroes, pets = player_heroes(units), pet_units(units, camp_pets)
        others = other_units(units, {**heroes, **pets})
        lang = lang_names(table, {**others, **heroes, **pets})
        fallback_names = names
        names, agree, differ = combine(lang, names)
        print(f"language table: {len(table)} rows; heroes named {sum(1 for t in heroes if t in lang)} of "
              f"{len(heroes)}, pets {sum(1 for t in pets if t in lang)} of {len(pets)}")
        print(f"units named {len(lang)} of {len(others) + len(heroes.keys() | pets.keys())} "
              f"(heroes {sum(1 for t in heroes if t in lang)}, pets {sum(1 for t in pets if t in lang and t not in heroes)}, "
              f"others {sum(1 for t in others if t in lang)})")
        print(f"agreement with the voice/tip names: {len(agree)} of {len(agree) + len(differ)}")
        for t in differ:
            print(f"differs {t}: table {lang[t]!r}, voice/tips {fallback_names[t][0]!r}")
        fairy = {int(r["FairyID"]): ("", str(r.get("DisplayName") or "")) for r in fairies if r.get("FairyID")}
        artifacts = lang_names(table, fairy)
        print(f"artifacts (Fairy) named {len(artifacts)} of {len(fairy)}")
    existing = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else {}
    content, kept = apply(existing, {t: n for t, (n, _) in names.items()}, args.force)
    for k, old, new in kept:
        print(f"kept {k}: {old!r} (ours {new!r}; --force to replace)")
    if args.dry_run:
        for t, (n, src) in sorted(names.items()):
            print(f"{t}\t{n}\t{src}")
        return 0
    write_json(out, content)
    print(f"{len(content)} entries -> {out}")
    if artifacts:
        art = ensure_outside_repo(out.with_name("artifact_names.json"))
        old = json.loads(art.read_text(encoding="utf-8")) if art.is_file() else {}
        art_content, art_kept = apply(old, artifacts, args.force)
        for k, o, new in art_kept:
            print(f"kept artifact {k}: {o!r} (ours {new!r}; --force to replace)")
        write_json(art, art_content)
        print(f"{len(art_content)} entries -> {art}")
    return 0


def write_json(path, content):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(content, f, ensure_ascii=False, indent=1)
        f.write("\n")


if __name__ == "__main__":
    sys.exit(main())
