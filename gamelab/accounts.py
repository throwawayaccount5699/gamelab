"""The game account as an explicit choice: the registry of named accounts and `pick` (ENV-2, step 1).

Why: more than one account can have captures in the work folder, and a tool that picks "the newest login" silently
follows whichever logged in last (ENV-2). A tool names the account instead.

Design (ENV-2):
- One private file per account, `WORK/keys/<name>.uid`, holding the uid and nothing else. One value per file,
  because the commit check treats each file's whole stripped content as a forbidden string (READ IN CODE
  `scripts/check_no_game_data.py`); a map of uids in one file would guard none of them.
- Optional non-secret settings by name in `WORK/keys/accounts.json`: `serial` (the emulator, `host:port` or adb's own
  name `emulator-N`) and `unlabelled` (true for at most one account: saved results with no account recorded belong
  to it).
- No default account and no environment variable. `pick` takes a name, a uid, or decides from the uids actually
  seen, and refuses when that is ambiguous.

No message here ever holds a uid or the content of a key file; they name the account and the file's name only.
Standard library and `gamelab.paths` only. The wrapper that reads captures is `tools/accounts.py` (a later step).
"""

import json
import re
from pathlib import Path

from gamelab import paths

NAME_RE = re.compile(r"[a-z][a-z0-9]{1,15}")
RESERVED = frozenset({"newest", "login", "template", "auto", "none", "all"})
UID_MAX = 2**63 - 1
SETTING_KEYS = ("serial", "unlabelled")
_SERIAL_RE = re.compile(r"[A-Za-z0-9._-]+:([0-9]{1,5})")
_EMULATOR_RE = re.compile(r"emulator-([0-9]{4})")


class AccountError(ValueError):
    """A registry file, a setting or a choice is wrong. The message never holds a uid or a file's content."""


def is_serial(value):
    """`host:port`, or `emulator-N` with N the even console port adb gives an emulator, 5554 to 5682."""
    if not isinstance(value, str):
        return False
    if m := _EMULATOR_RE.fullmatch(value):
        return int(m[1]) in range(5554, 5683, 2)
    m = _SERIAL_RE.fullmatch(value)
    return bool(m) and 0 < int(m[1]) < 65536


def _keys_folder(folder):
    return Path(folder) if folder is not None else paths.work_dir("keys")


def _parse_uid(path):
    """The uid in one key file, or AccountError naming the file."""
    try:
        text = path.read_bytes().decode("ascii").strip()
    except (OSError, UnicodeDecodeError):
        raise AccountError(f"{path.name}: cannot be read as a uid file") from None
    if not (text.isascii() and text.isdigit()):
        raise AccountError(f"{path.name}: must hold one positive whole number and nothing else")
    uid = int(text)
    if uid == 0 or uid > UID_MAX:
        raise AccountError(f"{path.name}: the number is out of range")
    return uid


def load(folder=None):
    """`{name: uid}` from the `*.uid` files of `folder` (default `work_dir("keys")`), sorted by name.

    No folder gives `{}`. Other files are ignored. Raises AccountError for a bad file, a bad name or two names with
    one uid."""
    base = _keys_folder(folder)
    if not base.is_dir():
        return {}
    table = {}
    owner = {}
    for path in sorted(base.iterdir(), key=lambda p: p.name):
        if path.suffix != ".uid":
            continue
        name = path.stem
        if path.is_dir():
            raise AccountError(f"{path.name}: is a folder, not a uid file")
        if not NAME_RE.fullmatch(name) or name in RESERVED:
            raise AccountError(
                f"{path.name}: the name must be lower case letters and digits, start with a letter, be 2 to 16 "
                f"characters and not one of {', '.join(sorted(RESERVED))}"
            )
        uid = _parse_uid(path)
        if uid in owner:
            raise AccountError(f"{owner[uid]} and {path.name} hold the same uid")
        owner[uid] = path.name
        table[name] = uid
    return table


def settings(folder=None):
    """`{name: {"serial": "host:port", "unlabelled": True}}` from `accounts.json`, or `{}` when it is absent.

    Raises AccountError for invalid JSON, a document that is not an object, an unknown account, an unknown key, a
    bad serial or `unlabelled` on more than one account."""
    base = _keys_folder(folder)
    path = base / "accounts.json"
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise AccountError("accounts.json: is not valid JSON") from None
    if not isinstance(doc, dict):
        raise AccountError("accounts.json: must be an object keyed by account name")
    known = load(base)
    unlabelled = []
    for name, entry in doc.items():
        if name not in known:
            raise AccountError("accounts.json: names an account that has no .uid file")
        if not isinstance(entry, dict):
            raise AccountError(f"accounts.json: the entry of {name} must be an object")
        for key, value in entry.items():
            if key not in SETTING_KEYS:
                raise AccountError(f"accounts.json: {name} has an unknown setting")
            if key == "serial" and not is_serial(value):
                raise AccountError(f"accounts.json: the serial of {name} must be host:port, or emulator-N with N an "
                                   "even number from 5554 to 5682")
            if key == "unlabelled" and not isinstance(value, bool):
                raise AccountError(f"accounts.json: unlabelled of {name} must be true or false")
        if entry.get("unlabelled"):
            unlabelled.append(name)
    if len(unlabelled) > 1:
        raise AccountError("accounts.json: unlabelled is set on more than one account")
    return doc


def name_of(table, uid):
    """The registered name of `uid`, or None."""
    for name, known in table.items():
        if known == uid:
            return name
    return None


def label(table, uid):
    """The name for a message: the registered name, or "an unregistered account". Never the uid."""
    return name_of(table, uid) or "an unregistered account"


def _names(table):
    return ", ".join(sorted(table)) if table else "none is registered"


def pick(table, seen, acct=None, uid=None):
    """The uid to use, or None when nothing was seen and nothing was chosen.

    `table` is `load()`'s result, `seen` the uids found in the folders actually read. `acct` (a name) and `uid` are
    exclusive. A name returns its registered uid whatever `seen` holds; a uid is returned as given; with neither,
    one seen uid is used and several are refused, naming the registered ones and counting the rest."""
    if acct is not None and uid is not None:
        raise AccountError("give an account name or a uid, not both")
    if acct is not None:
        if acct not in table:
            raise AccountError(f"unknown account {acct!r}: registered accounts: {_names(table)}")
        return table[acct]
    if uid is not None:
        return uid
    distinct = sorted(set(seen))
    if not distinct:
        return None
    if len(distinct) == 1:
        return distinct[0]
    named = sorted(n for n in (name_of(table, u) for u in distinct) if n)
    rest = len(distinct) - len(named)
    parts = []
    if named:
        parts.append(", ".join(named))
    if rest:
        parts.append(f"{rest} unregistered")
    raise AccountError(f"{len(distinct)} accounts found ({'; '.join(parts)}): choose one with --acct NAME")


def result_is_of(account_dict, uid, unlabelled_uid):
    """Whether a saved result belongs to `uid`.

    `account_dict` is the account the result recorded (a dict with a `uid`, or empty/None when none was recorded).
    A recorded uid must equal `uid`. A result with no recorded uid belongs to the `unlabelled` account, and to
    everyone when none is set."""
    recorded = account_dict.get("uid") if isinstance(account_dict, dict) else None
    if recorded:
        return recorded == uid
    return unlabelled_uid is None or unlabelled_uid == uid


# ---- the per-account areas and the one-account layout before `adopt` ---------------------------------------------------

def flat_items(work, names):
    """{"share": [...], "frontier": [...], "modes": [...]}: what `tools.accounts adopt` would move in the work folder
    `work`: `share/<digits>/` stage folders, every entry of `frontier/` that is not an account folder (a folder named by
    a registered account, `names`), and the `modes/*.json` files. Loose files in `share/` and `modes/state/` stay."""
    work = Path(work)

    def listing(folder):
        return sorted(folder.iterdir(), key=lambda p: p.name) if folder.is_dir() else []
    return {
        "share": [p for p in listing(work / "share") if p.is_dir() and p.name.isdigit()],
        "frontier": [p for p in listing(work / "frontier") if not (p.is_dir() and p.name in names)],
        "modes": [p for p in listing(work / "modes") if p.is_file() and p.suffix == ".json"],
    }


def require_adopted(work=None, table=None):
    """Raise AccountError when a registry exists and the work folder `work` (default: the one in use) still holds the
    one-account layout that `tools.accounts adopt NAME` moves. A tool that reads or writes a per-account area calls this
    first, so nothing re-plans or re-renders into an empty per-account folder before the move. No registry: no check."""
    table = load() if table is None else table
    if not table:
        return
    work = Path(work) if work is not None else paths.work_dir()
    items = flat_items(work, set(table))
    if any(items.values()):
        raise AccountError(
            f"the work folder still holds the one-account layout (share {len(items['share'])} stage folders, "
            f"frontier {len(items['frontier'])} entries, modes {len(items['modes'])} files): move it first with "
            "`python -m tools.accounts adopt NAME` (NAME: the account they belong to; `--dry-run` shows the counts)")

