"""The client's startup hotfix file for the hosted engine: store it, find out what it is, give it to a pack (SIM-22).

    .venv/bin/python -m tools.packwatch import FILE                    # keep a fetched file in WORK/hotfix/files/
    .venv/bin/python -m tools.packwatch describe [FILE] --pack PACK [--no-sandbox]   # run it in a child, play nothing
    .venv/bin/python -m tools.packwatch adopt --pack PACK [--file SHA] [--yes]
    .venv/bin/python -m tools.packwatch status
    .venv/bin/python -m tools.packwatch use --pack FOLDER --keep-as v126 [--plan]

Why: `gamelab.hotfix` plays a pack with the file that lies in its `hotfix/` folder. `adopt`
writes there after `describe`; `use` moves a file along with its pack. The engine plays any whole file for the pack's patch
that lies there, whoever put it there. No command gives a pack a new hotfix file yet (NOT_YET).

The file comes over plain HTTP and nobody signed it. The three checks of `tools.mystical check` show that it is whole,
not who made it. `describe` therefore runs it in a child process with a time limit, a bare environment and an empty
working folder, under macOS's `sandbox-exec` without network, without new processes and without a write outside a temporary
folder. It limits nothing else. Where there is no `sandbox-exec` it refuses, unless `--no-sandbox` is given. Bytecode is run
only from a stored file.

What may run is decided by the bytes: an engine process plays the pack and the file in its `hotfix/` folder, both with
the rights of this user. The limits that the engine puts on the game's Lua (`gamelab.sim.host`, SANDBOX) stop accidents. They
are no security boundary, because bytecode is not checked and our own Lua shares the state.

The file runs once to read the patch it names and, when that is the pack's, once more as the engine would, on the version
it names. FILE is a path, or the start of the sha256 of a stored file (default: the newest stored one). It is `unsure` when the chunk does not end at the three points,
names another pack, sets no version label, or uses a client name that the file adopted before did not. Those names are
what `gamelab.sim.host` counts as stubs: C# and native things that the client has and the engine has not. For the first
file there is nothing to compare with, and a line says so. The names show what an ordinary new file needs. They are no
safety check: a file can keep a name from being counted. An answer without anything unsure does not show that a file is
harmless.

- `adopt` describes the file on PACK and writes PACK's `hotfix/` when nothing is unsure. It never replaces a file. It is
  refused while a run holds its lock in the history's `spool/` folder, and for the pack in use and the packs of
  `WORK/packs/` without `--yes`, because stored results depend on what those play. At present it refuses always (NOT_YET).
- `status` says how many packs it looked at and which have a file. Without any pack it exits with 3.
- `use` makes the decoded pack in FOLDER (`WORK/packscope/<n>`) the pack in use, and keeps the one before it as `WORK/packs/<--keep-as>`, a name of `gamelab.packs.BY_LINE`: the battles of its lines play
  there from then on. Both packs are first compared with their manifests, file by file. The new pack moves to
  `WORK/igame-hotupdate-<n>`, a link stays in FOLDER, and the link `afk-work-hotupdate/igame` changes in one step. A
  hotfix file goes with its pack: the new pack's is in place before that link changes, and the old one leaves after it. In
  between, the pack in use has the file of another patch, which the engine refuses to play. Two packs of one patch would
  not be told apart that way, so with a hotfix file they are refused. At present a new pack with anything in its `hotfix/`
  folder is refused too, with `--plan` as well (NOT_YET). The target before goes into
  `WORK/packscope/in-use.json`, for the way back: point the link there again, put the kept pack's `hotfix/` back and take the kept folder away. It is refused while a run is live
  here or a run of the PC is not fetched, and while another `use` is at work (a lock on the work folder that ends with
  its process). `--plan` prints the steps and changes nothing. A run that stopped is run again
  with the same arguments: steps whose result is there count as done.

PACK is a name of `gamelab.packs.names()` or a pack's work folder. Output is counts, patch numbers and the start of a
sha256; nothing of the file's content.

Exit codes: 0 done; 1 the file is not adopted (it is for no hot update, another file is there), or the pack cannot come
into use (its files, or something is in the way); 2 a usage error, a missing file or key; 3 no decoded pack in the
folder, or none at all for `status`; 4 unsure; 5 refused: a run is live or not fetched, `--yes` is missing,
there is no sandbox, or it is not built yet.
"""
import argparse
import contextlib
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import hotfix, packs, pkg  # noqa: E402
from gamelab.paths import REPO_ROOT, WORK_DIR_ENV, InsideRepoError, ensure_outside_repo, work_dir  # noqa: E402
from tools import capture_coverage, history, mystical, packdiff, packtrace  # noqa: E402

CHILD = [sys.executable, "-m", "tools.packwatch", "here"]
TIMEOUT = 180  # seconds; the two loads take about two
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
# The last rule that fits decides. TMP is a real path. `sandbox-exec` becomes the child without a new process.
PROFILE = """(version 1) (allow default) (deny network*) (deny process-fork) (deny file-write*)
(allow file-write* (subpath (param "TMP")) (literal "/dev/null"))"""
# Why no pack is given a file yet, by `adopt` or by `use`; empty when every reader knows the hash of a pack with a file.
NOT_YET = "the stage browser, tools.multi_field and tools.mode_smoke do not know a pack with a hotfix file yet"
MOVED = "igame.moved"
# The probe's version is on no line, so the blocks for one version line do not run in it.
NO_VERSION = "afkarena_v0.0.0.0.0"
# The tables through which the client's battle code asks for changes. READ IN CODE: hu_Framework_Init.lua 16707 (config
# rows), hu_game_module1.lua 97490 (maps), hu_game_base.lua 41683-41997 (scripts). The chunk also fills
# HOTFIX_BATTLE_SKILL_DATA, which no file of the pack reads.
HOOKS = ("HOTFIX_BATTLE_CONFIG", "HOTFIX_BATTLE_MAP_DATA", "HOTFIX_NEW_BATTLE_MAP_DATA",
         *(f"backdoorHotfix{n}" for n in ("HeroScriptData", "SkillScriptData", "SkillExportData",
                                          "BlueprintActorLuaTableData", "NodeCanvasNodeLuaTableData",
                                          "NodeCanvasTaskLuaTableData", "SoundCommandLuaTableData")))


class Stop(Exception):
    """The command ends with exit code `code` and this message."""

    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


def main_work():
    return capture_coverage.main_work()


def pack_folder(pack, work):
    return packs.folder(pack, work) if pack in packs.names() else Path(pack).expanduser().resolve()


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def asset_key(work):
    path = Path(work) / "keys" / "asset.key"
    key = path.read_bytes().strip() if path.is_file() else b""
    if len(key) not in mystical.KEY_LENGTHS:
        raise Stop(2, f"no usable asset key in {path} (docs/design.md, \"Imported work\")")
    return key


# --- the child -------------------------------------------------------------------------------------------------------

def _run(chunk, version):
    """The runtime after `host.load` with `chunk` at the client's points, also when it failed."""
    from gamelab.sim import host
    lua = host.new_runtime(hotfix="off")
    hotfix.install(lua, chunk, version)
    try:
        host.load(lua)
    except Exception:  # keep.hotfix.ended says how far it came; the text of the error could quote the file
        pass
    return lua


def describe_here(chunk):
    """The child's answer about `chunk` on the pack of GAMELAB_WORK_DIR: {"version", "patch"} it names, and when that is
    this pack also {"ended", "label", "names", "hooks"}."""
    version = _run(chunk, NO_VERSION).eval("type(ed.packageInfo) == 'table' and ed.packageInfo.latest_version or nil")
    version = version if isinstance(version, str) else None
    out = {"version": version, "patch": hotfix.named_patch(version)}
    if out["patch"] is None or out["patch"] != hotfix.patch_number(work_dir()):
        return out
    lua = _run(chunk, version)
    label = lua.eval("math.tointeger(ed.battleCheckVersion)")
    phase = "hotfix "
    hits = [str(k)[len(phase):] for k in lua.keep.stubs.hits if str(k).startswith(phase)]
    count = lua.eval("function(n) local c = 0; for _ in pairs(type(ed[n]) == 'table' and ed[n] or {}) do c = c + 1 end; "
                     "return c end")
    return {**out, "ended": lua.keep.hotfix.ended, "label": label,
            "names": sorted({h.partition(" ")[0] for h in hits}),  # what follows a space is an argument, such as a path
            "hooks": {n: count(n) for n in HOOKS}}


def cmd_here(args):
    Path(args.answer).write_text(json.dumps(describe_here(Path(args.chunk).read_bytes())), encoding="utf-8")
    return 0


# --- describe --------------------------------------------------------------------------------------------------------

def sandbox():
    """True when this machine can run the child without network and without writes elsewhere."""
    return sys.platform == "darwin" and os.access(SANDBOX_EXEC, os.X_OK)


def box(tmp):
    """What goes before the child's command, so that it writes only below `tmp`, a real path."""
    return [SANDBOX_EXEC, "-D", f"TMP={tmp}", "-p", PROFILE]


def ask_child(chunk, folder, boxed=True):
    """`describe_here` in a child on the pack of `folder`, or None when it gave no answer in time."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp).resolve()
        ask, answer, empty = tmp / "chunk", tmp / "answer.json", tmp / "empty"
        ask.write_bytes(chunk)
        empty.mkdir()
        env = {WORK_DIR_ENV: str(folder), "PYTHONPATH": str(REPO_ROOT), "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": str(tmp)}
        try:
            subprocess.run([*(box(tmp) if boxed else []), *CHILD, str(ask), str(answer)], cwd=empty, timeout=TIMEOUT, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
            return json.loads(answer.read_text(encoding="utf-8"))
        except (subprocess.TimeoutExpired, OSError, ValueError):
            return None


def known_names(folder, work):
    """The client names the file adopted before uses: the pack's own, else the one adopted last; None without one."""
    own = hotfix.selected(folder, "auto")
    if own:
        return set(own.facts["names"])
    before = [e for e in hotfix.index(work).values() if e.get("adopted")]
    return set(max(before, key=lambda e: e["adopted"])["names"]) if before else None


def describe(data, folder, work, say=print, no_sandbox=False):
    """(facts for hotfix.json, chunk) of the file `data` on the pack in `folder`. Prints the line about it. Stop(4) when
    anything is unsure."""
    if not sandbox() and not no_sandbox:
        raise Stop(5, f"refused: no {SANDBOX_EXEC} here, so the file would run without a sandbox (--no-sandbox)")
    key = asset_key(work)
    passed = mystical.check(data, key)[1]
    points = len(hotfix.POINTS)
    if passed != 3:
        say(f"hotfix file: {passed} of 3 checks; not run")
        raise Stop(4, "unsure: the file is not a whole startup file")
    chunk = pkg.decode(data, key)[2]
    if chunk[:1] == b"\x1b" and hotfix.sha256(data) not in hotfix.index(work):
        say("hotfix file: 3 of 3 checks; not run")
        raise Stop(4, "unsure: it is bytecode and not in the store; import it first")
    got = ask_child(chunk, folder, not no_sandbox) or {}
    known = known_names(folder, work)
    unknown = sorted(set(got.get("names", ())) - known) if known is not None else []
    fits = got.get("patch") is not None and got["patch"] == hotfix.patch_number(folder)
    say(f"hotfix file: 3 of 3 checks; chunk ended at {got.get('ended', 0)} of {points} points; "
        f"names the pack: {'yes' if fits else 'no'}; unknown client names: {len(unknown)}")
    if known is None and got.get("names"):
        say(f"no file was adopted before: its {len(got['names'])} client names were compared with nothing")
    why = ("no answer from the child in time, or it died" if not got else
           "it names no patch" if got["patch"] is None else
           f"it is for patch {got['patch']}, the pack is {hotfix.patch_number(folder) or 'no single hot update'}; "
           "it was not run on it" if not fits else
           "the chunk did not end at every point" if got["ended"] != points else
           "it sets no version label" if got["label"] is None else
           "it uses client names that the file adopted before does not" if unknown else None)
    if why:
        raise Stop(4, f"unsure: {why}")
    return {"sha256": hotfix.sha256(data), "chunk_sha256": hotfix.sha256(chunk), **got}, chunk


def pick(work, name):
    """The bytes of the stored file whose sha256 begins with `name`, or of the newest stored one."""
    entries = hotfix.index(work)
    found = [s for s in entries if s.startswith(name)] if name else sorted(
        entries, key=lambda s: entries[s]["first_seen"])[-1:]
    if len(found) != 1:
        raise Stop(2, f"{len(found)} stored files {'begin with ' + name if name else ''}; import one first".replace("  ", " "))
    data = hotfix.stored(work, found[0]).read_bytes()
    if hotfix.sha256(data) != found[0]:
        raise Stop(4, "the stored file is not the one that was stored")
    return data


def read_file(name, work):
    path = Path(name).expanduser() if name else None
    if path is None or not path.is_file():
        return pick(work, name)
    return ensure_outside_repo(path).read_bytes()


def decoded(pack, work):
    folder = pack_folder(pack, work)
    if not packtrace.decoded(folder):
        raise Stop(3, f"no decoded pack in {folder} (igame/ with its manifest.json)")
    return folder


def cmd_import(args):
    work = main_work()
    path = ensure_outside_repo(Path(args.file).expanduser())
    if not path.is_file():
        raise Stop(2, f"no file {path}")
    data = path.read_bytes()
    passed = mystical.check(data, asset_key(work))[1]
    if passed != 3:
        raise Stop(4, f"not stored: {passed} of 3 checks")
    sha, new = hotfix.put(work, data, now())
    print(f"import: 3 of 3 checks; {'new' if new else 'known'} file {sha[:8]}; stored files: {len(hotfix.index(work))}")
    return 0


def cmd_describe(args):
    work = main_work()
    describe(read_file(args.file, work), decoded(args.pack, work), work, no_sandbox=args.no_sandbox)
    return 0


# --- adopt, status ---------------------------------------------------------------------------------------------------

def live_runs(work):
    """How many runs hold their lock in the history's spool folder."""
    base = history.history_dir(None if os.environ.get(history.HISTORY_ENV) else Path(work) / "history")
    return sum(1 for p in (base / "spool").glob("*.lock") if history._lock_state(p) == "held")


def in_use(work):
    return packs.folder(packs.DEFAULT, work)


def cmd_adopt(args):
    if NOT_YET:
        raise Stop(5, f"refused: {NOT_YET}")
    work = main_work()
    folder = decoded(args.pack, work)
    owned = ("the pack in use" if folder.resolve() == in_use(work).resolve() else
             "one of WORK/packs" if folder.resolve().parent == (Path(work) / "packs").resolve() else None)
    if owned and not args.yes:
        raise Stop(5, f"refused: this is {owned}, and stored results depend on what it plays (--yes)")
    if hotfix.patch_number(folder) is None:
        raise Stop(1, "not adopted: the pack's manifest names no single hot update, so no hotfix file belongs to it")
    live = live_runs(work)
    if live:
        raise Stop(5, f"refused: {live} runs are live, and their battles would change on the way")
    data, there = pick(work, args.file), hotfix.selected(folder, "auto")
    if there:
        if there.sha256 != hotfix.sha256(data):
            raise Stop(1, "not adopted: the pack has another hotfix file, and no command replaces one yet")
        print("adopted already")
        return 0
    facts, chunk = describe(data, folder, work)
    target = ensure_outside_repo(folder / hotfix.FOLDER)
    part = target.with_name(f"{target.name}.part-{os.getpid()}")
    try:
        part.mkdir()
        for name, body in ((hotfix.FILE, data), (hotfix.CHUNK, chunk), (hotfix.FACTS, facts)):
            hotfix.write(part / name, body)
        os.rename(part, target)
    finally:
        shutil.rmtree(part, ignore_errors=True)
    hotfix.note(work, facts["sha256"], adopted=now(), names=facts["names"], patch=facts["patch"], label=facts["label"])
    print(f"adopted: file {facts['sha256'][:8]} for patch {facts['patch']}; "
          f"the pack plays as {hotfix.pack_hash(folder, 'auto')}, without it as {packs.manifest_hash(folder)}")
    return 0


def all_packs(work):
    """The folders of the named packs and those in WORK/packscope that hold a decoded pack."""
    named = [packs.folder(n, work) for n in packs.names(work)]
    return [f for f in (*named, *sorted((Path(work) / "packscope").glob("*"))) if packtrace.decoded(f)]


def cmd_status(args):
    work = main_work()
    files = {f: hotfix.selected(f, "auto") for f in all_packs(work)}
    for folder, file in files.items():
        if file:
            print(f"  {folder.name}: file {file.sha256[:8]}, patch {file.facts['patch']}")
    used = files.get(in_use(work))
    print(f"packs looked at: {len(files)}; packs with a file: {sum(1 for f in files.values() if f)}; "
          f"pack in use: {'file ' + used.sha256[:8] if used else 'no file'}")
    return 0 if files else 3


# --- use -------------------------------------------------------------------------------------------------------------

def not_fetched(work):
    """How many runs of the PC have a ticket here and are not fetched (the rule of `scripts/pc.py runs --local`)."""
    return sum(1 for p in (Path(work) / "pc-runs").glob("*/ticket.json") if not (p.parent / "fetched").exists())


def whole(folder, what):
    """Stop(1) unless the pack's files are those of its manifest."""
    got = packdiff.verify(folder, packdiff.entries_of(folder))
    if got["differ"] or got["missing"] or got["unlisted"]:
        raise Stop(1, f"nothing changed: the files of {what} are not those of its manifest: differ {got['differ']}, "
                      f"missing {got['missing']}, not in the manifest {got['unlisted']}")


def part_of(part, pack):
    """True when every file of folder `part` is in folder `pack` with equal bytes."""
    files = [p for p in part.rglob("*") if p.is_symlink() or not p.is_dir()]
    return all(not p.is_symlink() and (q := pack / p.relative_to(part)).is_file() and p.read_bytes() == q.read_bytes()
               for p in files)


def contents(folder):
    """{name: bytes} of the files below `folder`, empty without one. A link is equal to nothing."""
    return {p.relative_to(folder).as_posix(): object() if p.is_symlink() else p.read_bytes()
            for p in folder.rglob("*") if p.is_symlink() or not p.is_dir()}


def mix(now, old, new):
    """True when each file of `now` is one of `old` or of `new`, or a part that a stopped write left."""
    return all(body in (old.get(n), new.get(n)) or re.search(r"\.part-\d+$", n) for n, body in now.items())


def between(now, old, new):
    """True when `swap_file` can stop at the files `now` on its way from `old` to `new`: nothing of `old` is gone before
    all of `new` is there."""
    return mix(now, old, new) and (old.keys() <= now.keys() or
                                   bool(new) and all(now.get(n) == body for n, body in new.items()))


def leads_to(link, target):
    return link.is_symlink() and link.exists() and link.resolve() == Path(target).resolve()


def point(link, target):
    """Make `link` a link to `target` in one step, also when it is one already."""
    part = link.with_name(f"{link.name}.part")
    part.unlink(missing_ok=True)
    try:
        part.symlink_to(target)
        os.replace(part, link)
    finally:
        part.unlink(missing_ok=True)


def keep_old(work, keep, old, file):
    """`keep` as a pack folder of the old pack: links to its files and the keys, and a copy of its hotfix folder."""
    part = keep.with_name(f".{keep.name}.part")
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True)
    try:
        for name, target in (("igame", old), ("keys", Path(work) / "keys")):
            (part / name).symlink_to(os.path.relpath(target, keep))
        if file.is_dir():
            shutil.copytree(file, part / hotfix.FOLDER)
        os.rename(part, keep)
    finally:
        shutil.rmtree(part, ignore_errors=True)


def is_kept(work, keep, old):
    """True when `keep` is what `keep_old` makes of `old`, its hotfix folder aside."""
    names = {p.name for p in keep.iterdir()} if keep.is_dir() and not keep.is_symlink() else set()
    return names - {hotfix.FOLDER} == {"igame", "keys"} and leads_to(keep / "igame", old) and \
        leads_to(keep / "keys", Path(work) / "keys")


def move_pack(fresh, goal):
    """Rename the pack folder `fresh` to `goal` and leave a link. The link is made first, under the name MOVED: a run
    that stops in between still knows where the pack went."""
    moved = fresh.with_name(MOVED)
    if os.path.lexists(fresh):
        point(moved, os.path.relpath(goal, fresh.parent))
        os.rename(fresh, goal)
    os.replace(moved, fresh)


def swap_file(used, new):
    """Give the pack in use the hotfix files of `new`, or none. Its old ones are in the kept pack. Each file is replaced in
    one step and none is taken away before, so a stop leaves files that do not fit together, which `hotfix.selected`
    refuses, and never a pack without its file."""
    target, want = used / hotfix.FOLDER, contents(new / hotfix.FOLDER)
    for name, body in want.items():
        hotfix.write(target / name, body)
    for name in contents(target).keys() - want.keys():
        (target / name).unlink()
    if target.is_dir() and not want:
        shutil.rmtree(target)


def use_steps(work, new, keep_as):
    """[(what it does, whether that is there already, a function that does it)] of `use`. What is there is judged by
    what it holds, so a run that stopped goes on where it was. Stop when it cannot be done; nothing is changed."""
    used, keep = in_use(work), Path(work) / "packs" / keep_as
    link, fresh, number = used / "igame", new / "igame", hotfix.patch_number(new)
    if not link.is_symlink() or not packtrace.decoded(used):
        raise Stop(1, f"nothing changed: {link} is no link to a decoded pack")
    if number is None:
        raise Stop(1, "nothing changed: the manifest of the new pack names no single hot update")
    goal, notes = Path(work) / f"igame-hotupdate-{number}", Path(work) / "packscope" / "in-use.json"
    told = json.loads(notes.read_text(encoding="utf-8")) if notes.is_file() else []
    noted = bool(told) and (told[-1]["now"], told[-1]["kept_as"]) == (str(goal), keep_as)
    moved = leads_to(fresh, goal) and not goal.is_symlink()
    # The link points to the new pack: a stopped run of this very command, or a pack that was in use before it.
    switched = moved and noted and leads_to(link, goal) and is_kept(work, keep, used / told[-1]["before"])
    old = (keep / "igame" if switched else link).resolve()
    if not switched and (fresh.resolve() == old or packs.manifest_hash(new) == packs.manifest_hash(used)):
        raise Stop(1, "nothing changed: this is the pack in use")
    if fresh.is_symlink() and not moved:
        raise Stop(1, f"nothing changed: {fresh} is a link, not the pack itself")
    file = used / hotfix.FOLDER
    kept = os.path.lexists(keep)
    if kept and not is_kept(work, keep, old):
        raise Stop(1, f"nothing changed: {keep} is there already")
    # The kept pack has the old file. Without a kept pack no step was done, and the pack in use has it.
    first = keep if kept else used
    old_files, new_files, now_files = (contents(f / hotfix.FOLDER) for f in (first, new, used))
    file_first = hotfix.selected(new, "auto") is not None  # HotfixError for a file that is not whole
    has_file = hotfix.selected(first, "auto") is not None
    if (file_first or has_file) and hotfix.patch_number(first) == number:
        raise Stop(1, f"nothing changed: both packs are of patch {number}, so the hotfix file of one would play on the other")
    if switched:
        whole(keep, "the kept pack")
        if not mix(now_files, old_files, new_files):
            raise Stop(1, f"nothing changed: {file} holds a file of neither pack")
    elif not (between(now_files, old_files, new_files) if file_first else now_files == old_files):
        raise Stop(1, f"nothing changed: {keep} is there already, with another hotfix file than {file}")
    steps = [(f"keep pack {packs.manifest_hash(keep if switched else used)} as packs/{keep_as}: links to {old.name} and keys"
              + (", and its hotfix file" if has_file else ", no hotfix file"),
              kept, lambda: keep_old(work, keep, old, file))]
    aside = new / f"{goal.name}-before"
    before = aside if moved or not os.path.lexists(goal) else goal
    if os.path.lexists(before):
        if before.is_symlink() or not before.is_dir() or not part_of(before, fresh) or \
                before == goal and os.path.lexists(aside):
            raise Stop(1, f"nothing changed: {before} is there already, with files that the new pack has not")
        steps.append((f"set {goal.name} aside in {new.name}/: each of its files is in the new pack too",
                      before == aside, lambda: os.rename(goal, aside)))
    entry = {"at": now(), "before": os.readlink(link), "now": str(goal), "kept_as": keep_as}
    steps += [
        (f"move the new pack {packs.manifest_hash(new)} to {goal.name}, and leave a link in {new.name}/", moved,
         lambda: move_pack(fresh, goal)),
        ("write the target before into packscope/in-use.json", switched or noted and told[-1]["before"] == entry["before"],
         lambda: hotfix.write(notes, [*told, entry]))]
    last = [("the pack in use: " + ("the new pack's hotfix file" if file_first else "no hotfix file"),
             now_files == new_files and file.is_dir() == bool(new_files) and (file_first or switched),
             lambda: swap_file(used, new)),
            (f"point {used.name}/igame to {goal.name}", switched, lambda: point(link, goal))]
    return steps + (last if file_first else last[::-1])


@contextlib.contextmanager
def only_one(work):
    """Stop(5) while another process is in here. The lock is on the work folder itself: it leaves no file, and it ends with
    its process, however that ends."""
    if history.fcntl is None:
        raise Stop(5, "refused, nothing changed: this system has no file locks")
    fd = os.open(work, os.O_RDONLY)
    try:
        try:
            history.fcntl.flock(fd, history.fcntl.LOCK_EX | history.fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop(5, "refused, nothing changed: another `use` is at work on this work folder") from None
        except OSError as e:
            raise Stop(5, f"refused, nothing changed: the work folder cannot be locked ({type(e).__name__})") from None
        yield
    finally:
        os.close(fd)


def cmd_use(args):
    work = main_work()
    if args.keep_as not in packs.BY_LINE.values():
        raise Stop(2, f"--keep-as is one of {', '.join(sorted(set(packs.BY_LINE.values())))}: gamelab.packs.BY_LINE has no "
                      "line for another name")
    new = ensure_outside_repo(pack_folder(args.pack, work))
    with only_one(work):
        return use(args, work, new)


def use(args, work, new):
    """`cmd_use` under its lock."""
    if NOT_YET and contents(new / hotfix.FOLDER):  # before the move below, which changes something
        raise Stop(5, f"refused, nothing changed: the new pack has a hotfix file, and {NOT_YET}")
    if not os.path.lexists(new / "igame") and (new / MOVED / "manifest.json").is_file():
        if args.plan:
            raise Stop(1, "the last run stopped inside the move of the new pack; run the command without --plan to go on")
        os.replace(new / MOVED, new / "igame")
        print(f"finished the move that the last run stopped in: {new.name}/igame leads to the new pack")
        try:
            return switch(args, work, new)
        except Stop as e:
            raise Stop(e.code, str(e).replace("nothing changed", "nothing else changed")) from e
    return switch(args, work, new)


def switch(args, work, new):
    """The checks and the steps of `use`, once the new pack is under its name."""
    decoded(new, work)
    steps = use_steps(work, new, args.keep_as)
    whole(in_use(work), "the pack in use")
    whole(new, "the new pack")
    print("both packs: every file is the one of its manifest")
    live, away = live_runs(work), not_fetched(work)
    busy = f"{live} runs are live here, {away} runs of the PC are not fetched" if live or away else ""
    left = sum(1 for _, there, _ in steps if not there)
    if busy and left and not args.plan:
        raise Stop(5, f"refused, nothing changed: {busy}")
    for n, (text, there, do) in enumerate(steps, 1):
        if there or args.plan:
            print(f"  {n}. {'done before: ' * there}{text}")
            continue
        try:
            do()
        except OSError as e:
            raise Stop(1, f"stopped at step {n} of {len(steps)} ({text}): {type(e).__name__}; the steps before it are done. "
                          "Run the same command again: it finds them done and goes on from here") from e
        print(f"  {n}. done: {text}")
    if args.plan:
        print(f"plan: {len(steps)} steps" + f", {len(steps) - left} done before" * (left < len(steps)) + ", nothing changed"
              + (f"; refused now: {busy}" if busy and left else ""))
    else:
        print(f"pack in use: {hotfix.pack_hash(in_use(work), 'auto')}; the one before: {args.keep_as}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.packwatch", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    pack_help = f"one of {', '.join(packs.names())}, or a pack's work folder"
    p = sub.add_parser("import", help="keep a fetched startup file in the store")
    p.add_argument("file")
    p.set_defaults(run=cmd_import)
    p = sub.add_parser("describe", help="run a startup file on a pack in a child process; no battle")
    p.add_argument("file", nargs="?", help="a path, or the start of a stored file's sha256 (default: the newest stored)")
    p.add_argument("--pack", required=True, help=pack_help)
    p.add_argument("--no-sandbox", action="store_true", help="run it with network and file access of this user")
    p.set_defaults(run=cmd_describe)
    p = sub.add_parser("adopt", help="give a pack the stored file that is for it")
    p.add_argument("--pack", required=True, help=pack_help)
    p.add_argument("--file", metavar="SHA", help="the start of the file's sha256 (default: the newest stored)")
    p.add_argument("--yes", action="store_true", help="also for the pack in use or a pack of WORK/packs")
    p.set_defaults(run=cmd_adopt)
    p = sub.add_parser("status", help="which packs have a file")
    p.set_defaults(run=cmd_status)
    p = sub.add_parser("use", help="make a decoded pack the pack in use and keep the one before it")
    p.add_argument("--pack", required=True, help="the work folder that holds the new pack")
    p.add_argument("--keep-as", required=True, metavar="NAME", help="the name in WORK/packs/ of the pack in use now")
    p.add_argument("--plan", action="store_true", help="print the steps, change nothing")
    p.set_defaults(run=cmd_use)
    p = sub.add_parser("here", help="the child of describe: the pack of GAMELAB_WORK_DIR, in this process")
    p.add_argument("chunk")
    p.add_argument("answer")
    p.set_defaults(run=cmd_here)
    args = ap.parse_args(argv)
    try:
        return args.run(args)
    except Stop as e:
        print(e, file=sys.stderr)
        return e.code
    except InsideRepoError as e:
        print(e, file=sys.stderr)
        return 2
    except packdiff.NoPack as e:
        print(e, file=sys.stderr)
        return 3
    except hotfix.HotfixError as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
