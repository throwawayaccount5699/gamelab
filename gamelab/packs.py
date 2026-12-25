"""Which decoded script pack plays which recorded battle (SIM-13).

Why: the hosted engine runs one pack per process (`gamelab.sim.host` caches the schema files and pool, and reads the
pack from `GAMELAB_WORK_DIR`), and a battle reproduces only on the pack of its battle-server version
(`BtOutput.btSvrVersion`). This module holds that mapping so one parent can start one process per pack.

Evidence: docs/sim/rules.md row "Scripts by battle-server version" (SIM-11, SIM-12): version 125010 plays on its own
pack; the 126 line plays on the hot-update pack. A version with no row plays on the hot-update pack: MEASURED for
the 126 line, ASSUMED for 125003 and 125005 (one battle each).

A new pack becomes the hot-update pack by `tools.packwatch use`, which keeps the one before it as `WORK/packs/v126`.
From then on the versions of its lines (`BY_LINE`, the version without its last three digits) play there, and any other
version on the hot-update pack; while that folder is not there nothing changes (SIM-22).

It lives outside `gamelab/sim/` on purpose: `tools.stage_pngs.code_digest` hashes every file there.
"""
import hashlib
from pathlib import Path

from gamelab import paths

DEFAULT = "hotupdate"
BY_BT_VERSION = {125010: "v125010"}
BY_LINE = {125: "v126", 126: "v126"}  # only when WORK/packs/ has the pack; a version of BY_BT_VERSION goes first


def main_work():
    """The main work folder of the one in use, which may be a pack's own folder: the children that play one pack run there."""
    work = paths.work_dir()
    if work.parent.name in ("packs", "packscope"):
        return work.parent.parent
    main = work.parent / paths.WORK_DIR_NAME
    return main if work == paths.hotupdate_work_dir(main) else work


def _kept(work):
    """The names of BY_LINE whose pack is there."""
    work = main_work() if work is None else Path(work)
    return {n for n in BY_LINE.values() if (work / "packs" / n).is_dir()}


def names(work=None):
    """Every pack name, DEFAULT first, then the others sorted. `work`: the main work folder (default: the one in use)."""
    return [DEFAULT] + sorted({*BY_BT_VERSION.values(), *_kept(work)} - {DEFAULT})


def pack_of(bt_version, work=None):
    """The name of the pack that plays battles of `bt_version`; `work` as in `names`."""
    version = int(bt_version)
    name = BY_BT_VERSION.get(version) or BY_LINE.get(version // 1000)
    return name if name in BY_BT_VERSION.values() or (name and name in _kept(work)) else DEFAULT


def folder(name, work):
    """The work folder holding pack `name`, given the main work folder."""
    if name not in {DEFAULT, *BY_BT_VERSION.values(), *BY_LINE.values()}:
        raise ValueError(f"unknown pack {name!r}; known: {names(work)}")
    if name == DEFAULT:
        return paths.hotupdate_work_dir(work)
    return Path(work) / "packs" / name


def available(folder):
    """True when the pack's scripts and schema are decoded there (the rule of `host.available`) and its request
    key is there too.

    Why the key: a child runs with `GAMELAB_WORK_DIR` set to the pack folder and reads `keys/request.key` from it
    (`codec.request_key()`); `tools.replay_battles` exits without one. A pack without the key is then "not
    available" (reported MISSING) instead of failing the whole run. `tools.mix_pkg` does not create the `keys`
    link: the operator links `keys` into a new pack folder. A symlink to a file counts.
    """
    d = Path(folder) / "igame"
    return ((d / "Src" / "game_base.luae").is_file() and (d / "Pb" / "igame.pbe").is_file()
            and (Path(folder) / "keys" / "request.key").is_file())


def manifest_hash(folder):
    """First 16 hex of the sha256 of the pack's `igame/manifest.json`, or ''."""
    m = Path(folder) / "igame" / "manifest.json"
    return hashlib.sha256(m.read_bytes()).hexdigest()[:16] if m.is_file() else ""
