"""The client's startup hotfix file: where it is kept, which pack it belongs to, and which battles play with it (SIM-22).

Why: at start-up the client fetches one file of Lua (`mystical.codee`, SRV-3) and runs it over its script pack. It
replaces battle code and config rows and sets the version label of the battle server, so a battle of that label is the
pack plus the file. The hosted engine played the pack alone.

Which file plays (no dates are used):

- A file belongs to one pack and lies beside its `igame/`: `<pack folder>/hotfix/`. A pack folder without one plays as
  before. `tools.packwatch adopt` writes the folder and `use` moves it along with its pack. The engine plays any whole
  file for the pack's patch that lies there, whoever put it there.
- A file is for the patch number it names, which must be the number in the `build` field of the pack's manifest (written
  by `tools.decode_pkg`). A manifest whose build is not one plain hot-update number (a mix, an app build) takes no file.
- A recorded battle plays with the file when the file's label equals the battle's server version, else without
  (`mode_for`). That every change of battle code moves the label is ASSUMED (1 file seen).
- GAMELAB_HOTFIX is `auto` (default: the pack's file, when it has one) or `off`.

`<pack folder>/hotfix/` holds the file as fetched, its decoded chunk (`mystical.luae`) and `hotfix.json`, what
`tools.packwatch describe` found out about it with the sha256 of both. The chunk is there because the machine that only
runs battles never gets the asset key (docs/second-machine.md), as `igame/` is the decoded pack.

`WORK/hotfix/` of the main work folder is the store: every file ever seen, by sha256, with `index.json`. That folder is
also where a file of the main work folder's own pack would lie. The two do not collide: that pack is an app build.

Identity: `pack_hash` is the manifest's hash when no file plays, so every key made before is unchanged. With a file it is
16 hex of sha256 over the manifest's hash, the file's sha256 and `applied_by`, the code below that applies it: that code
decides what the file does in the engine and is in no engine digest.

It lives outside `gamelab/sim/` because `tools.stage_pngs.code_digest` hashes every file there.
"""
import hashlib
import json
import os
import re
from pathlib import Path
from typing import NamedTuple

from gamelab import packs
from gamelab.paths import ensure_outside_repo

ENV = "GAMELAB_HOTFIX"
MODES = ("auto", "off")
FOLDER, FILE, CHUNK, FACTS = "hotfix", "mystical.codee", "mystical.luae", "hotfix.json"


class HotfixError(RuntimeError):
    """A hotfix file that must not be played, or that failed. The text never holds content of the file."""


class Hotfix(NamedTuple):
    sha256: str   # of the file as fetched
    chunk: bytes  # the decoded Lua chunk
    facts: dict   # hotfix.json


class Versions(NamedTuple):
    """The pack hash of a battle by its server version: `file` for the version `label`, else `plain`."""
    label: int | None
    file: str
    plain: str

    def of(self, bt_version):
        return self.file if self.mode(bt_version) == "auto" else self.plain

    def mode(self, bt_version):
        """The mode of `gamelab.sim.host.new_runtime` for a recorded battle of this server version."""
        return "auto" if self.label is not None and int(bt_version) == self.label else "off"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def mode(value=None):
    """"auto" or "off": `value`, else GAMELAB_HOTFIX, else "auto"."""
    value = value or os.environ.get(ENV) or "auto"
    if value not in MODES:
        raise ValueError(f"{ENV} or hotfix= must be one of {', '.join(MODES)}, not {value!r}")
    return value


def patch_number(folder):
    """The patch number of the pack in `folder` as text, or None when its manifest names no single hot update."""
    try:
        build = json.loads((Path(folder) / "igame" / "manifest.json").read_text(encoding="utf-8"))["build"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    # `-<8 hex>`: a second pack of one patch (tools.emu pull-pack). A mix ("...+AFK...ipa:1") is no hot update.
    m = re.fullmatch(r"hotupdate-(\d+)(?:-[0-9a-f]{8})?", build) if isinstance(build, str) else None
    return m.group(1) if m else None


def named_patch(version):
    """The patch number at the end of a client version (`afkarena_v1.8.3.2.1463096`), or None."""
    m = re.fullmatch(r"afkarena_v\d+\.\d+\.\d+\.\d+\.(\d+)", version or "")
    return m.group(1) if m else None


def right_pack(folder, patch):
    """HotfixError unless the pack in `folder` is patch `patch`."""
    have = patch_number(folder)
    if have is None:
        raise HotfixError("the pack's manifest names no single hot update, so no hotfix file belongs to it")
    if have != str(patch):
        raise HotfixError(f"the hotfix file is for patch {patch}, the pack is patch {have}")


def selected(folder, mode_=None):
    """The hotfix file that the pack in `folder` plays with, or None. HotfixError when there is one that is not whole
    or not for this pack: playing without it would give a battle the wrong key."""
    if mode(mode_) == "off":
        return None
    d = Path(folder) / FOLDER
    there = [(d / n).is_file() for n in (FILE, CHUNK, FACTS)]
    if not any(there):
        return None
    if not all(there):
        raise HotfixError(f"{d} is not whole: it needs {FILE}, {CHUNK} and {FACTS}")
    data, chunk = (d / FILE).read_bytes(), (d / CHUNK).read_bytes()
    if not data or not chunk:
        raise HotfixError(f"an empty hotfix file in {d}")
    try:
        facts = json.loads((d / FACTS).read_text(encoding="utf-8"))
        want, patch, _ = (facts["sha256"], facts["chunk_sha256"]), facts["patch"], (facts["version"], int(facts["label"]))
    except (ValueError, KeyError, TypeError) as e:
        raise HotfixError(f"{d / FACTS} is not readable ({type(e).__name__})") from None
    if want != (sha256(data), sha256(chunk)):
        raise HotfixError(f"the hotfix file in {d} is not the one of its {FACTS}")
    right_pack(folder, patch)
    return Hotfix(want[0], chunk, facts)


# --- in the engine ---------------------------------------------------------------------------------------------------

# The client runs the chunk when it has decoded it, again after `game_common` and again after `game_map`, `game_module`
# and `game_flat_schema` (READ IN CODE, hu_App.lua near lines 5,000, 9,700 and 11,150). `game_base` is loaded before the
# first run: `Prepare` requires it, and only then `OnStart` begins the task that loads the file (hu_App.lua 320-331,
# 2231-2262, 2838-2855, 3203-3234). The third argument of `LoadMysticalCode`, which becomes `ed.isHotFix`, is nil at
# start-up and false later; it is true only for a file fetched again in a running game (hu_game_base.lua 17718-17743,
# 21100-21127), which is not played here. So the chunk runs three times, before any battle config is read.
POINTS = ("game_base", "game_common3", "game_flat_schema")

# What the client has at start-up and the host has not: a closed list, so that a name the file needs and this lacks
# stops the load. Only `currVersion` decides battle code (the chunk's blocks for one version line).
STAND_INS = r"""
return function(version, mkstub)
  local app = ed.Application
  app.config = app.config or {}  -- InitConfig: the table of Game.json; the chunk writes the gate hosts into it
  app.sysLang = 'en'  -- InitSysLang (hu_App.lua 10350): text only
  app.currVersion = version  -- ResetVersion (hu_App.lua 2438-2500): the stored version, on a patched client the newest
  app.app_version_table = {1, 8, 21}  -- hu_App.lua 463-471: the app build's version (AppInfo.json); an old-build check
  -- The download store and its JSON coder: patch bookkeeping and crash reports. Every access is counted.
  for _, n in ipairs({'DownloadStorage', 'Json'}) do ed[n] = mkstub('ed.' .. n) end
  -- Framework/Init 59446, 59966, on the download store: no patch folders, and not installed over an older app.
  function ed.VersionManager:GetPatchVersions() return {} end
  function ed.VersionManager:CheckReuse() return false end
  function ed.CrashSightReporter:SetStringKeyValue() end  -- the crash reporter is native
end
"""

# `state`: `ended`, the runs that came to their end, and `error`, the text of the first that did not. That text can quote
# the file, so it stays in the runtime. The chunk can replace every global, so what is used after its first run is a local,
# and neither `state` nor `stubs` is a global.
_INSTALL = r"""
return function(chunk, version, stand_ins, points, load, stubs, state)
  local xpcall, traceback, pack, unpack, run = xpcall, debug.traceback, table.pack, table.unpack, run_chunk
  local error, assert, tostring, match, mkstub = error, assert, tostring, string.match, mkstub
  run_chunk = function(bytes, name)
    local r = pack(run(bytes, name))
    local at = points[match(name, '^Src/(.+)%.luae$')]
    if at then
      local phase = stubs.phase
      stubs.phase = 'hotfix'
      local ok, e = xpcall(function()
        stand_ins(version, mkstub)
        ed.isHotFix = false
        assert(load(chunk, '=(mystical)'))()
      end, traceback)
      stubs.phase = phase
      if not ok then
        state.error = tostring(e)
        error('the startup hotfix file failed at point ' .. at .. ' of ' .. points.count, 0)
      end
      state.ended = state.ended + 1
    end
    return unpack(r, 1, r.n)
  end
end
"""


def install(lua, chunk, version):
    """Make a runtime of `gamelab.sim.host.new_runtime` run `chunk` at the client's three points of `host.load`. Returns
    the `state` of _INSTALL, which is `lua.keep.hotfix` too."""
    points = lua.table_from({**{b: i for i, b in enumerate(POINTS, 1)}, "count": len(POINTS)})
    keep = getattr(lua, "keep", None)  # the game's own `load` takes no bytecode
    # `selected` compared the chunk with `hotfix.json`, which shows a whole folder and not an origin
    state = lua.table_from({"ended": 0})
    if keep:
        keep.hotfix = state
    lua.execute(_INSTALL)(chunk, version, lua.execute(STAND_INS), points, keep.load if keep else lua.globals().load,
                          keep.stubs if keep else lua.table_from({"phase": "load"}), state)
    return state


def applied_by():
    """The sha256 of the code that applies a file: the points, the stand-ins and the installer."""
    return sha256(json.dumps([POINTS, STAND_INS, _INSTALL]).encode())


def _with_file(manifest_hash, file_sha):
    return sha256(f"{manifest_hash} {file_sha} {applied_by()}".encode())[:16]


def pack_hash(folder, mode_=None):
    """The hash of what the engine plays on the pack in `folder`: its manifest's alone, or with the file's."""
    plain, file = packs.manifest_hash(folder), selected(folder, mode_)
    return _with_file(plain, file.sha256) if file and plain else plain


def versions(folder, mode_=None):
    """The `Versions` of the pack in `folder`."""
    plain, file = packs.manifest_hash(folder), selected(folder, mode_)
    if not file or not plain:
        return Versions(None, plain, plain)
    return Versions(int(file.facts["label"]), _with_file(plain, file.sha256), plain)


def mode_for(bt_version, folder, mode_=None):
    """The mode a recorded battle of server version `bt_version` plays in on the pack in `folder`."""
    return versions(folder, mode_).mode(bt_version)


# --- the store -------------------------------------------------------------------------------------------------------

def store(work):
    """`WORK/hotfix` of the main work folder `work`; refused inside the repository."""
    return ensure_outside_repo(Path(work) / FOLDER)


def write(path, data):
    """Write bytes, or anything else as JSON, whole or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(data, bytes):
        data = (json.dumps(data, indent=1, sort_keys=True) + "\n").encode("utf-8")
    part = path.with_name(f"{path.name}.part-{os.getpid()}")
    try:
        part.write_bytes(data)
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def index(work):
    """{sha256: {"first_seen", "last_seen", "size", and what `note` added}} of the stored files."""
    path = store(work) / "index.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def stored(work, sha):
    return store(work) / "files" / f"{sha}.codee"


def note(work, sha, **more):
    """Add fields to the index entry of a stored file."""
    entries = index(work)
    entries[sha] = {**entries[sha], **more}
    write(store(work) / "index.json", entries)


def put(work, data, now):
    """Store the bytes of a file, seen at `now` (text); returns (sha256, True when it is new). shortcut: no lock, as
    `gamelab.packscope.register`: one short command typed by hand."""
    if not data:
        raise HotfixError("the hotfix file is empty")
    sha, entries = sha256(data), index(work)
    new = sha not in entries
    write(stored(work, sha), data)
    entries[sha] = {"first_seen": now, "size": len(data), **entries.get(sha, {}), "last_seen": now}
    write(store(work) / "index.json", entries)
    return sha, new
