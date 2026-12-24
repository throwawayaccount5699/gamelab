"""Which entries of a decoded script pack can matter to a battle, and one key over them (SIM-20).

Why: a stored battle is tied to the pack that played it, and most of a pack is view code that the battle engine never
opens. This module names what is left out. It is a list of what a battle does NOT read, never of what it reads: an
entry nobody has looked at (a new class, an added file) counts as part of the battle. `battle_key` hashes everything
else, so two packs with one key give the engine the same bytes. `<history dir>/pack_keys.json` remembers the keys of
the packs seen, and `same` answers which packs' battles count for a pack. `canon` is the first registered of them, and
`register` begins a table with the pack in use: the battles of that pack stay under its own hash. A pack that comes into
use later goes by the hash of the first equal pack. No stored row and no other key changes: deleting the table undoes
it.

Evidence: the classes of LEFT_OUT are checked by `tools.packtrace`, which records every file the hosted engine opens
or probes at start-up and in stored battles and fails when one of them is in a class below. `Src/Gameplay/` is not in
the list on purpose: the engine reads files of it at start-up (MEASURED with the same recorder). The manifest's
`sha256` is the hash of the file as `tools.decode_pkg` writes it, which is the file the host opens (READ IN CODE
there; `tools.packdiff key --verify` compares a pack with its files).

It lives outside `gamelab/sim/` because `tools.stage_pngs.code_digest` hashes every file there.
"""
import hashlib
import json
import os
import re
from pathlib import Path

from gamelab.paths import ensure_outside_repo

# The version of LEFT_OUT and of the key's format. A change of either needs a new number: keys of two versions must
# never compare equal (tests/test_packscope.py pins the pair).
RULES = 1

# A name that ends in "/" is a folder with everything below it; any other name is that one entry.
LEFT_OUT = ("Src/UI/", "Src/EffectScore/", "Src/Extensions/", "Src/Tools/", "Src/Analysis/", "Src/Actor/",
            "Src/MapGroupData/", "jsone/", "Src/Main.luae", "Src/game_debug.luae")

TABLE = "pack_keys.json"


class PackKeyError(ValueError):
    """A pack that gets no key, or a table that cannot be used."""


def normal(name):
    """True when `name` is a relative path with "/" between its parts and no part that is empty, "." or "..". Any other
    name may point at a file of another folder than it seems to."""
    return isinstance(name, str) and "\\" not in name and not {"", ".", ".."} & set(name.split("/"))


def left_out(name):
    """The class of LEFT_OUT that holds pack entry `name` (its manifest name, "/" between folders), or None. A name that
    is not `normal` is in no class."""
    if not normal(name):
        return None
    for c in LEFT_OUT:
        if name == c or (c.endswith("/") and name.startswith(c)):
            return c
    return None


def battle_key(entries):
    """16 hex over RULES and the (name, sha256) pairs of a pack that are not left out, in any order. Raises
    PackKeyError for an empty list, a name that is not `normal` or is there twice and an entry without a hash (one that
    did not decode), left out or not: such a pack is not understood."""
    entries = list(entries)
    if not entries:
        raise PackKeyError("the pack has no entries")
    odd = sum(1 for n, _ in entries if not normal(n))
    if odd:
        raise PackKeyError(f"{odd} entry names of the pack are not in normal form (an empty part, '.', '..' or a "
                           f"backslash)")
    if len({n for n, _ in entries}) != len(entries):
        raise PackKeyError("the pack lists an entry twice")
    bad = sum(1 for _, sha in entries if not sha)
    if bad:
        raise PackKeyError(f"{bad} entries of the pack have no sha256")
    kept = sorted([n, sha] for n, sha in entries if not left_out(n))
    return hashlib.sha256(json.dumps([RULES, kept]).encode()).hexdigest()[:16]


def _key(value):
    """`value` when it has the form `battle_key` gives, else PackKeyError: two broken keys must not look equal."""
    if not (isinstance(value, str) and re.fullmatch("[0-9a-f]{16}", value)):
        raise PackKeyError("not a battle key")
    return value


def _read(history_dir):
    """{manifest hash: {"key", "n"}} of the table; {} when there is none. Raises PackKeyError when it cannot be used."""
    path = Path(history_dir) / TABLE
    try:
        table = json.loads(path.read_text(encoding="utf-8"))
        rules = table["rules"]
        packs = {str(h): {"key": _key(p["key"]), "n": int(p["n"])} for h, p in table["packs"].items()}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise PackKeyError(f"{path} is not readable as a table of pack keys ({type(e).__name__})") from e
    if rules != RULES:
        raise PackKeyError(f"{path} was made with rules {rules}, this code has rules {RULES}")
    return packs


def register(history_dir, pack_hash, key, in_use):
    """Add a pack to the table of `history_dir`; True when it was new. A pack that is there keeps its place. `in_use` is
    the manifest hash of the pack in use. PackKeyError, and nothing is written, for another pack while the table lacks
    that one, and for that one when an equal pack is there already: `canon` would answer the other pack for it. A table
    that cannot be used is never overwritten: PackKeyError, and the caller deletes it to start again.
    shortcut: no lock; it is one short command typed by hand, and the rename keeps the file whole."""
    if not pack_hash:
        raise PackKeyError("the pack has no manifest hash")
    _key(key)
    path = ensure_outside_repo(Path(history_dir) / TABLE)
    packs = _read(history_dir)
    if pack_hash in packs:
        if packs[pack_hash]["key"] != key:
            raise PackKeyError(f"{path} holds another key for pack {pack_hash}")
        return False
    if pack_hash != in_use and in_use not in packs:
        raise PackKeyError(f"not registered: the pack in use ({in_use or 'no manifest'}) is not in {path}. Register "
                           f"it first: tools.packdiff key --pack hotupdate --register")
    if pack_hash == in_use and any(p["key"] == key for p in packs.values()):
        raise PackKeyError(f"not registered: {path} holds an equal pack that was registered before the pack in use, "
                           f"so its battles would go by that pack's hash. The only way on: delete the table and "
                           f"register again, the pack in use first")
    packs[pack_hash] = {"key": key, "n": max((p["n"] for p in packs.values()), default=0) + 1}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"rules": RULES, "packs": packs}, f, indent=1)
        f.write("\n")
    os.replace(tmp, path)
    return True


def _group(history_dir, pack_hash):
    """The registered packs with the key of `pack_hash`, first registered first; [] when nothing is known of it."""
    try:
        packs = _read(history_dir)
    except PackKeyError:
        return []
    key = packs.get(pack_hash, {}).get("key")
    return sorted((h for h, p in packs.items() if p["key"] == key), key=lambda h: packs[h]["n"])


def same(history_dir, pack_hash):
    """The manifest hashes whose battles count for `pack_hash`: always itself, and the registered packs with its key.
    With no table, one that cannot be read or one of other rules it is `pack_hash` alone."""
    return frozenset(_group(history_dir, pack_hash)) | {pack_hash}


def canon(history_dir, pack_hash):
    """The first registered pack of `same`, or `pack_hash` when it is not registered."""
    return next(iter(_group(history_dir, pack_hash)), pack_hash)
