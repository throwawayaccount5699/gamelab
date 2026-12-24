"""Which captures the real-data tests play, by test module (ENV-7).

Why: a capture folder's name can carry an account and a date, so no name stands in the repository. A test that needs
certain captures lists them in the work folder instead, in WORK/test-captures.json: one object, each key a test
module's name, each value a list of folder names under `captures/streams`. Without the file those tests skip.
"""
import json

from gamelab.paths import WORK_DIR_NAME, main_checkout, work_dir

FILE = "test-captures.json"


def _work():
    """The work folder that holds captures: the one in use, else the one beside the main checkout (GAMELAB_WORK_DIR may
    name the hot-update folder, which has none)."""
    work = work_dir()
    return work if (work / "captures" / "streams").is_dir() else main_checkout().parent / WORK_DIR_NAME


def named(key):
    """(folders, listed): the listed folders of `key` that exist, in the listed order, and how many are listed.
    ([], 0) when the file or the key is missing or is not of the form above. Raises ValueError for a name that could
    leave the streams folder; the message does not repeat the name."""
    work = _work()
    try:
        table = json.loads((work / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], 0
    names = table.get(key) if isinstance(table, dict) else None
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        return [], 0
    if any(n in ("", ".") or ".." in n or "/" in n or "\\" in n for n in names):
        raise ValueError(f'a name under "{key}" in WORK/{FILE} is not a plain folder name')
    folders = [work / "captures" / "streams" / n for n in names]
    return [f for f in folders if f.is_dir()], len(names)


def needs(key):
    """The skip message: it names the file and the key, never a folder."""
    return f'needs the captures listed under "{key}" in WORK/{FILE}'
