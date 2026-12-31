"""Build the LuaJIT engine of the simulator into the work folder (SIM-23; what it is: gamelab/luajit).

    .venv/bin/python -m tools.luajit_build [--lupa ARCHIVE]     # make the build for this checkout, and add the pack in use to it
    .venv/bin/python -m tools.luajit_build --status                # which build and pack; exit 1 when the engine would refuse

Run it again after a change of the translator or the patches, and after each game update. A build that is there is kept: then only the
pack is added, which takes seconds.

Steps: compile the translator with Rust's cargo; take lupa's source (downloaded once from PyPI, or --lupa; its hash must be the one in uv.lock),
which has LuaJIT's in it; apply gamelab/luajit/patches; compile both into one Python module with make and gcc; then load the pack's
battle bundles once, which fills the cache with their translation. Everything goes to WORK/luajit/<hash of the sources>/, and
nothing of it belongs in the repository: the cache is translated game code.

Rust is taken from GAMELAB_TOOLS_DIR (default ~/.local/gamelab-tools)/rust, or from the PATH. x86-64 Linux only (the patches change LuaJIT's x64
interpreter).

Exit codes: 0 built, or usable; 1 --status: not usable; 2 a tool is missing, or a step failed.
"""
import argparse
import hashlib
import importlib.metadata
import io
import json
import os
import platform
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import tomllib
import urllib.request
from pathlib import Path

ENGINE = "GAMELAB_SIM_ENGINE"
if "gamelab" not in sys.modules:
    os.environ.pop(ENGINE, None)  # else `gamelab` would ask for the build that this makes
from gamelab import luajit, packs, paths  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
JOBS = "4"


class Stop(Exception):
    pass


def run(what, *cmd, **kw):
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    if p.returncode:
        raise Stop(f"{what} failed (exit {p.returncode}):\n{(p.stderr or p.stdout)[-2000:]}")
    return p.stdout


def cargo():
    """(cargo, its environment), or Stop."""
    rust = Path(os.environ.get("GAMELAB_TOOLS_DIR") or Path.home() / ".local/gamelab-tools") / "rust"
    own = rust / "cargo" / "bin" / "cargo"
    if own.is_file():
        return own, {**os.environ, "RUSTUP_HOME": str(rust / "rustup"), "CARGO_HOME": str(rust / "cargo")}
    found = shutil.which("cargo")
    if not found:
        raise Stop(f"no Rust: neither {own} nor a cargo in the PATH (https://rustup.rs)")
    return found, dict(os.environ)


def translator(target, **more_env):
    """Compiles the translator below `target`; gives the program."""
    exe, env = cargo()
    run("cargo", exe, "build", "--release", "--locked", "--offline", "-j", JOBS, cwd=luajit.HERE / "translator",
        env={**env, "CARGO_TARGET_DIR": str(target), **more_env})
    return Path(target) / "release" / "luat"


def lupa_source(given, tmp):
    """The folder with lupa's source, unpacked from an archive with the hash in uv.lock."""
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    sdist = next(p["sdist"] for p in lock["package"] if p["name"] == "lupa")
    file = Path(given) if given else luajit.builds() / sdist["url"].rpartition("/")[2]
    there = given or file.is_file()
    if there:
        data = file.read_bytes()
    else:
        with urllib.request.urlopen(sdist["url"], timeout=60) as r:
            data = r.read()
    if "sha256:" + hashlib.sha256(data).hexdigest() != sdist["hash"]:
        raise Stop(f"{file if there else sdist['url']} has another hash than in uv.lock")
    if not there:
        file.write_bytes(data)
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        t.extractall(tmp, filter="data")
    return next(Path(tmp).iterdir())


def patched_luajit(source, folder):
    """LuaJIT's source from lupa's, with our patches, in `folder`."""
    shutil.copytree(source / "third-party" / "luajit21", folder, ignore=shutil.ignore_patterns(".git"))
    for patch in sorted((luajit.HERE / "patches").glob("*.patch")):
        run(f"{patch.name}", "git", "apply", "--whitespace=nowarn", patch, cwd=folder,
            env={**os.environ, "GIT_CEILING_DIRECTORIES": str(folder.parent)})


def module(source, tmp, out):
    """lupa's LuaJIT module with the patched LuaJIT in it. -Bsymbolic: it must not take functions of another Lua in the process."""
    version = importlib.metadata.version("lupa")
    if f"__version__ = '{version}'" not in (source / "lupa" / "version.py").read_text().replace('"', "'"):
        raise Stop(f"{source} is not lupa {version}, the one that is installed")
    lj = Path(tmp) / "luajit"
    patched_luajit(source, lj)
    run("make", "make", "-C", lj / "src", "-j", JOBS, "libluajit.a", "CFLAGS=-fPIC",
        "XCFLAGS=-DLUAJIT_ENABLE_GC64 -DLUAJIT_ENABLE_LUA52COMPAT")
    run("gcc", "gcc", "-shared", "-fPIC", "-O2", f"-I{sysconfig.get_paths()['include']}", f"-I{lj / 'src'}", f"-I{source / 'lupa'}",
        source / "lupa" / "luajit21.c", lj / "src" / "libluajit.a", "-o", out, "-lm", "-ldl", "-Wl,-Bsymbolic")


def build(given):
    """Makes the folder of this source, and puts it into place when it is whole."""
    if platform.machine() != "x86_64" or sys.platform != "linux":
        raise Stop("only for x86-64 Linux")
    for tool in ("make", "gcc", "git"):
        if not shutil.which(tool):
            raise Stop(f"{tool} is missing")
    luajit.builds().mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="new-", dir=luajit.builds()) as tmp:
        tmp = Path(tmp)
        new = tmp / "build"
        (new / "cache").mkdir(parents=True)
        shutil.copy2(translator(tmp / "target"), new / "luat")
        (tmp / "lupa").mkdir()
        module(lupa_source(given, tmp / "lupa"), tmp, new / "luajit21.so")
        write_manifest(new, {"source": luajit.source_hash(), "lupa": importlib.metadata.version("lupa"),
                             "helpers": run("luat", new / "luat", "helpers").strip(), "packs": []})
        if luajit.folder().is_dir():  # one of its files is missing; the cache stays
            for name in ("luat", "luajit21.so", "build.json"):
                (new / name).replace(luajit.folder() / name)
        else:
            new.rename(luajit.folder())


def write_manifest(folder, data):
    file = folder / "build.json"
    new = file.with_suffix(".new")
    new.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    new.replace(file)


def add_pack():
    """Records the pack in use and translates its battle bundles."""
    where, name = luajit.pack()
    if not name:
        raise Stop(f"no decoded pack in {where} (igame/manifest.json): the build knows no pack yet")
    data = luajit.manifest()
    before = data["packs"]
    write_manifest(luajit.folder(), {**data, "packs": sorted({*before, name})})
    code = "from gamelab.sim import host; host.load(host.new_runtime())"
    try:
        run("loading the pack", sys.executable, "-c", code, cwd=ROOT, env={**os.environ, ENGINE: "luajit"})
    except Stop:
        write_manifest(luajit.folder(), data)
        raise
    return where, name


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--lupa", metavar="ARCHIVE", help="lupa's source archive instead of a download")
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.status:
            luajit.check()
        else:
            try:
                luajit.manifest()
            except luajit.NoBuild:
                build(a.lupa)
            add_pack()
    except luajit.NoBuild as e:
        print(e, file=sys.stderr)
        return 1
    except (Stop, OSError) as e:
        print(e, file=sys.stderr)
        return 2
    print(f"{luajit.folder()}: ready for the pack {packs.manifest_hash(paths.work_dir())}. Use it with {ENGINE}=luajit")
    return 0


if __name__ == "__main__":
    sys.exit(main())
