"""The simulator on LuaJIT: the game's battle code, translated, plays the same battles in less time (SIM-23). Off by default.

    GAMELAB_SIM_ENGINE=luajit     every runtime that `gamelab.sim.host.new_runtime` makes in this process, and in the processes it
                                  starts, runs on LuaJIT. Unset, empty or `lua54`: the stock engine, and nothing of this is loaded.

It needs a build (`python -m tools.luajit_build`), which lies in the work folder under `luajit/`, because it holds translated game
code. A build is for one state of the translator and the patches (`source_hash`: its folder has that name) and for the packs it was
made for (`build.json`). Without a build that fits, importing the host or making a runtime raises `NoBuild`: there is no silent way back to
the stock engine. The variable is read when `gamelab` is imported; a later change is refused where a key is made.

Who may use it: only a command whose battles the stock engine checks. A search (`tools.lineup`, also when `tools.stage_pngs` or
`tools.modes` starts it) has them played again (`tools.confirm`);
`tools.opt_bench`, `scripts/sim_bench.py` and `tools.check_sim` compare engines and store no battle. Each sets `may_play` in the
processes where it plays. In every other command `host.run` refuses LuaJIT; reading the game's tables stays allowed.

How it works. The game's scripts are Lua 5.4 bytecode, which LuaJIT cannot load. `load` (rt.lua) hands each chunk to `_compile`:
the translator (`translator/`, Rust) writes it as Lua source, LuaJIT compiles that, and the result is kept in the build's `cache/` under
the hash of the bytecode. So another pack or a new hotfix can never meet an old translation. Text goes through the real Lua 5.4
compiler first. `patches/` changes LuaJIT where its tables behave otherwise than Lua 5.4's, and where it could not compile the
game's code. rt.lua is the library of Lua 5.4 on it.

What differs from the stock engine. The use in battles was counted once, on a stock engine with counters, in 360 random battles
("no battle": 0 times there); every result was equal on both engines, also where battles use a difference. `tests/test_luajit.py`
(DIFFERENCES) has a program for most of these; when one of them gives the same on both engines, this list must change.

- Numbers are doubles. Battles use these:
  - A whole number is an integer: 1.0 is written `1`, 1e15 as 1000000000000000, `math.type(1.0)` is "integer" (no battle asks that), and Python
    gets an int (equal, but JSON text shows it).
  - Integers above 2^53 are rounded, do not wrap at 64 bits (but in the game's generator), and `math.maxinteger` is 2^63.
  - The integer 0 can be -0 when it is made from a negative number (`0 * -1`, `math.ceil(-0.5)`, `math.fmod(-6, 3)`): `1 / x` is then
    -inf, and `math.atan(0, x)` can be pi. Battles make many such zeros. Known and not fixed: `math.atan2` gets
    some of them, then gives -pi for pi, and a battle can end with another damage. The 360 battles did not show it; a search did.
- For the same reason a whole number by the float 0.0 is an error, too (`//` and `%`), as by the integer 0. No battle.
- Where Lua 5.4 raises an error, these go on. Not counted: bit operations on fractions (but `&`, `|`, `~` with two operands raise it), on strings,
  and on numbers from 2^63 on; `math.fmod(x, 0)` (nan); `string.format('%d', 2.5)`; `utf8.len` with places outside the string.
- Metamethods. Those of `//`, `%`, `^` and the bit operations are never called: an error, and `x ^ 2` calls `__mul`. `__eq` is only
  called when both tables have the same function. `__concat` gets a number as a string. A `__call` that is itself a table with
  `__call` is an error. No battle uses any of these.
- Patterns. One that can match nothing (`[^,]*`) also matches the nothing right after a match, as in Lua 5.1. `string.gmatch` ignores its third
  argument. A zero byte ends a pattern. No battle.
- `tonumber` also takes 'inf', 'nan' and binary numbers ('0b11'). Battles give it texts that start so, with no difference in a result.
- `math.random` is another generator, so its numbers differ for the same seed. Battles call it, with no difference in a result.
- Missing, all with an error: variables with `<close>`, `coroutine.close`, `utf8.offset`, `string.packsize`, `warn`, all formats of `string.pack`
  but f, d, i4, I4 and i8 alone, UTF-8 above 0x10FFFF, and `table.unpack` of very many values (Lua 5.4 takes up to a million). No
  battle uses the first five.
- `string.format` with `%q` of a number, and `%p`, write another text. `table.sort` of more than 100 items in a very uneven order can put equal items
  elsewhere: 5.4 itself then goes by the clock. `debug` knows no lines, and other upvalues. No battle uses the first three.
- The texts of errors are LuaJIT's. An error in the game's code names its chunk, but no line.
- The place of an object among the keys of a table is its address on both engines: where that decides the order of `pairs`, the stock
  engine's own answer is chance, and so is it here.
- Endless recursion through the callback of `string.gsub`, or through `coroutine.wrap`, crashes the process (the C stack is full); the
  stock engine raises an error after 200 levels. A `__tostring` that calls `tostring` of its own object never ends. Other endless
  recursion is an error on both. No battle has done any of this.

Known and not fixed: with a memory limit (`max_memory`) that is reached while LuaJIT starts to record a trace, the process can crash
(`trace_start` in lj_trace.c fails before it has set the place of the new trace, and `blacklist_pc` then writes to an old one). The simulator
sets no limit.

Like `gamelab.no_battle`, this is not in `gamelab/sim`, and host.py does not know it: the text of those files is in the key of
every saved result. `digest` or `stamp` is in those keys only when LuaJIT is selected (`tools.stage_pngs.code_digest`,
`tools.history.engine_digest`, `tools.opt_bench.pack_id`, the `inputs` of `tools.raid` and `tools.floor_teams`):
results of the two engines are kept apart, and those of the stock engine keep their keys.
"""
import ctypes
import functools
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path

VARIABLE = "GAMELAB_SIM_ENGINE"
HOST = "gamelab.sim.host"
HERE = Path(__file__).resolve().parent
BUILD = ".venv/bin/python -m tools.luajit_build"
# More and larger traces than LuaJIT's defaults: the game's code is large. A side trace is made after 250 exits and tried once.
JIT_OPTIONS = ("maxtrace=65000", "maxmcode=1000000", "sizemcode=4096", "maxsnap=1000", "hotloop=3000", "hotexit=250",
               "maxside=3", "tryside=1")


class NoBuild(BaseException):
    """There is no LuaJIT build that fits, or it is broken. No Exception: a search takes each of those for a battle that is lost."""


UNCONFIRMED = (f"{VARIABLE}=luajit is only for searches, whose battles the stock engine plays again (tools.confirm), and for comparing engines: "
               "the battles of this command would stay unconfirmed. Unset the variable for it")
may_play = False   # may this process play battles on LuaJIT? See the docstring
_at_import = None  # what `selected` said when gamelab was imported
_failure = None    # the first NoBuild of a compilation in this process


def selected():
    """Is LuaJIT asked for? ValueError when that changed since the import: the host is one engine's by then."""
    name = os.environ.get(VARIABLE, "")
    if name not in ("", "lua54", "luajit"):
        raise ValueError(f"{VARIABLE} must be lua54 or luajit, not {name!r}")
    if _at_import not in (None, name == "luajit"):
        raise ValueError(f"{VARIABLE} was changed after gamelab was imported: set it before the process starts")
    return name == "luajit"


@functools.lru_cache(maxsize=None)
def source_hash():
    """Hash of all that decides a build: the translator, the patches, and the versions of lupa and Python."""
    import importlib.metadata
    h = hashlib.sha256(f"lupa {importlib.metadata.version('lupa')} {sys.implementation.cache_tag}".encode())
    for f in sorted([*HERE.glob("translator/Cargo.*"), *HERE.glob("translator/src/*.rs"), *HERE.glob("patches/*.patch")]):
        h.update(f"\0{f.relative_to(HERE).as_posix()}\0".encode() + f.read_bytes())
    return h.hexdigest()[:12]


def digest():
    """What the keys of saved results get: nothing for the stock engine."""
    if not selected():
        return b""
    return b"\0luajit " + source_hash().encode() + b"".join((HERE / f).read_bytes() for f in ("__init__.py", "rt.lua"))


def stamp():
    """The same for the `inputs` of a result file: {} for the stock engine."""
    return {"engine": "luajit " + hashlib.sha256(digest()).hexdigest()[:16]} if selected() else {}


def may_reuse(inputs):
    """May a search on this process's engine take a result file with these `inputs` for its own? One of LuaJIT must say that the stock
    engine has confirmed it."""
    return inputs.get("engine") == stamp().get("engine") and ("engine" not in inputs or "confirmed" in inputs)


def builds():
    """The folder with all builds; every pack's work folder shares the main one."""
    from gamelab import packs
    return packs.main_work() / "luajit"


def folder():
    return builds() / source_hash()


def pack():
    """(folder, hash) of the pack in use."""
    from gamelab import packs, paths
    return paths.work_dir(), packs.manifest_hash(paths.work_dir())


def manifest():
    """build.json of the build for this source."""
    file = folder() / "build.json"
    if not file.is_file():
        others = sorted(f.parent.name for f in builds().glob("*/build.json"))
        raise NoBuild(f"{VARIABLE}=luajit, but there is no LuaJIT build for translator and patches {source_hash()} in {builds()} "
                      + (f"(stale: {', '.join(others)})" if others else "(there is none at all)") + f". Make it: {BUILD}")
    for name in ("luat", "luajit21.so"):
        if not (folder() / name).is_file():
            raise NoBuild(f"the LuaJIT build in {folder()} has no {name}. Make it again: {BUILD}")
    return json.loads(file.read_text(encoding="utf-8"))


def check():
    """Raises NoBuild when the build is missing, or was not made for the pack in use."""
    known, (where, now) = manifest()["packs"], pack()
    if now not in known:
        raise NoBuild(f"{VARIABLE}=luajit, but the LuaJIT build {source_hash()} was not made for the pack in {where} "
                      f"(it is {now or 'a pack without manifest.json'}; the build knows {', '.join(known) or 'none'}). "
                      f"Add it: {BUILD}")


@functools.lru_cache(maxsize=None)
def _module():
    """lupa's LuaJIT module, from the build."""
    file = folder() / "luajit21.so"
    loader = importlib.machinery.ExtensionFileLoader("lupa.luajit21", str(file))
    try:
        module = importlib.util.module_from_spec(importlib.util.spec_from_file_location("lupa.luajit21", file, loader=loader))
        loader.exec_module(module)
    except ImportError as e:
        raise NoBuild(f"the LuaJIT build is broken: {e}. Delete {folder()}, and make it again: {BUILD}") from e
    return module


@functools.lru_cache(maxsize=None)
def _compilers():
    """Text to Lua 5.4 bytecode, and LuaJIT source to LuaJIT bytecode; each gives (False, message) for an error."""
    from lupa import lua54
    code = "function(s, name, strip) local f, e = %s if not f then return false, e end return string.dump(f, strip) end"
    kw = {"encoding": None, "unpack_returned_tuples": True}
    return (lua54.LuaRuntime(**kw).eval(code % "load(s, name, 't')"),
            _module().LuaRuntime(**kw).eval(code % "loadstring(s, name)"))


def _compile(name, address, size, is_text):
    """`_compiled`, and a failure is kept for `whole`: the game may catch the error."""
    global _failure
    try:
        return _compiled(name, address, size, is_text)
    except (NoBuild, OSError) as e:
        _failure = e if isinstance(e, NoBuild) else NoBuild(f"the LuaJIT build in {folder()} is broken: {e}")
        raise _failure from e


def whole(function):
    """`function`, but it raises NoBuild when a chunk could not be compiled: without it the game would play on, and play otherwise."""
    @functools.wraps(function)
    def checked(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        finally:
            if _failure:
                raise _failure
    return checked


def _only_checked(run):
    """`run`, but it ends the command with `UNCONFIRMED` where nobody has set `may_play`. SystemExit: a search takes an Exception for a lost battle."""
    @functools.wraps(run)
    def checked(*args, **kwargs):
        if not may_play:
            raise SystemExit(UNCONFIRMED)
        return run(*args, **kwargs)
    return checked


def _intact(file):
    """Is this cache file as it was written? It starts with the hash of the rest."""
    try:
        data = file.read_bytes()
    except FileNotFoundError:
        return False
    return data[:32] == hashlib.sha256(data[32:]).digest()


def _compiled(name, address, size, is_text):
    """For rt.lua's `load`: the file with the LuaJIT bytecode of a chunk after 32 bytes (an absolute path), or the message of a syntax
    error."""
    chunk = ctypes.string_at(int(address), int(size))
    cache = folder() / "cache"
    file = cache / hashlib.sha256(f"{name}\0{is_text}\0".encode() + chunk).hexdigest()[:40]
    if _intact(file):
        return str(file)
    from_text, from_source = _compilers()
    if is_text:
        chunk = from_text(chunk, name.encode(), False)
        if isinstance(chunk, tuple):
            return chunk[1].decode(errors="replace")
    p = subprocess.run([folder() / "luat"], input=chunk, capture_output=True)
    if p.returncode or not p.stdout:
        raise NoBuild(f"the translator fails on {name[:80]!r}: {p.stderr.decode(errors='replace')[-300:]}")
    code = from_source(p.stdout, name.encode(), True)
    if isinstance(code, tuple):
        raise NoBuild(f"LuaJIT refuses the translation of {name[:80]!r}: {code[1].decode(errors='replace')[:300]}")
    with tempfile.NamedTemporaryFile(dir=cache, delete=False) as f:  # other processes may write the same one
        f.write(hashlib.sha256(code).digest() + code)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, file)
    return str(file)


@functools.lru_cache(maxsize=None)
def runtime_class():
    """lupa's LuaRuntime, with Lua 5.4's library and compiler in it. Needs a build, but no pack."""
    helpers = manifest()["helpers"]
    base = _module().LuaRuntime
    library = (HERE / "rt.lua").read_text(encoding="utf-8")

    class Runtime(base):
        keep = None  # as in gamelab.sim.host
        replaced = {}  # {the host's Lua: this engine's}

        def __init__(self, **_):  # lupa reads the arguments when it creates the object
            self.engine = base.execute(self, "local text, compile, helpers = ... "
                                             "return assert(loadstring(text, '@rt.lua'))(compile, helpers)", library, _compile, helpers)
            self._load = base.eval(self, "load")
            for option in JIT_OPTIONS:
                self.engine.jit.opt.start(option)

        def execute(self, code, *args):
            chunk = self._load(self.replaced.get(code, code), "=<python>")
            if isinstance(chunk, tuple):
                raise _module().LuaError(chunk[1])
            return chunk(*args)

        def eval(self, code, *args):
            return self.execute("return " + code, *args)
    return Runtime


def _replace(text, old, new):
    if text.count(old) != 1:
        raise NoBuild(f"gamelab/sim/host.py has changed: gamelab/luajit does not find its text {old[:60]!r} once")
    return text.replace(old, new)


def _host_lua(host):
    """{the host's own Lua: the same for LuaJIT}. Two reasons: it packs numbers into strings only to round them, and it packs the
    results of `pcall` into a table at every call. LuaJIT compiles neither."""
    hex_native = _replace(host.HEX_NATIVE, 'local function f32(x) return (string.unpack("f", string.pack("f", x))) end',
                          "local f32 = HOST_F32")
    smooth = _replace(host.SMOOTH_NATIVE, 'local function f32(x) return (unpack("f", pack("f", x))) end', "local f32 = HOST_F32")
    start, end = '    local bits = unpack("<i8"', "  end\n  return f32(s)\nend\nHOST_FMA32"
    _replace(smooth, start, "")
    _replace(smooth, end, "")
    smooth = smooth[:smooth.index(start)] + "    s = HOST_ODD(s, (t > 0) == (s > 0))\n" + smooth[smooth.index(end):]
    client_call = _replace(host.CLIENT_CALL, """ed.clientCall = function(...)
  CLIENT_DEPTH = CLIENT_DEPTH + 1
  local r = table.pack(pcall(cc, ...))
  CLIENT_DEPTH = CLIENT_DEPTH - 1
  if not r[1] then error(r[2], 0) end
  return table.unpack(r, 2, r.n)
end""", """local function done(ok, ...)
  CLIENT_DEPTH = CLIENT_DEPTH - 1
  if not ok then error((...), 0) end
  return ...
end
ed.clientCall = function(...)
  CLIENT_DEPTH = CLIENT_DEPTH + 1
  return done(pcall(cc, ...))
end""")
    # the host runs this one after all bundles: from here on, the generator must know when it gets a seed (H.mulw)
    client_call += "\nlocal srand, fresh = ed.srand, HOST_FRESH_SEED\ned.srand = function(x) srand(x) fresh() end\n"
    vector3 = _replace(host.VECTOR3_INJECT, """  tbl[name] = function(...)
    if inside then return f(...) end
    inside = true
    for i = 1, #NAMES do V[NAMES[i]] = org[i] end
    local r = table.pack(pcall(f, ...))
    for i = 1, #NAMES do V[NAMES[i]] = new[i] end
    inside = false
    if not r[1] then error(r[2], 0) end
    return table.unpack(r, 2, r.n)
  end""", """  local function done(ok, ...)
    for i = 1, #NAMES do V[NAMES[i]] = new[i] end
    inside = false
    if not ok then error((...), 0) end
    return ...
  end
  tbl[name] = function(...)
    if inside then return f(...) end
    inside = true
    for i = 1, #NAMES do V[NAMES[i]] = org[i] end
    return done(pcall(f, ...))
  end""")
    return {host.HEX_NATIVE: hex_native, host.SMOOTH_NATIVE: smooth, host.CLIENT_CALL: client_call, host.VECTOR3_INJECT: vector3}


# The game's binary search gets its C version as soon as the first bundle has defined it: later bundles keep a copy.
RUN_CHUNK = """local run, bseek = run_chunk, ...
run_chunk = function(bytes, name)
  local r = run(bytes, name)
  if name == 'Src/Framework/Init.luae' then table.bseek = bseek(table.bseek) end
  return r
end"""


def patch(host):
    """Makes `host.new_runtime` give LuaJIT runtimes."""
    import lupa
    from lupa import lua54
    check()
    new_runtime = host.new_runtime
    host._runtime_class = runtime_class
    runtime_class().replaced = _host_lua(host)
    # The host, and tools that read its tables, ask `lupa.lua54` what a value is, and catch its error. Everybody else's own
    # runtimes stay Lua 5.4.
    both = types.ModuleType("lupa.lua54")
    both.__dict__.update(vars(lua54))
    both.LuaError = (lua54.LuaError, _module().LuaError)
    both.lua_type = lambda value: lua54.lua_type(value) or _module().lua_type(value)
    lupa.lua54 = both

    @functools.wraps(new_runtime)
    def new_luajit_runtime(*args, **kwargs):
        check()
        lua = new_runtime(*args, **kwargs)
        g, engine = lua.globals(), lua.engine
        g.HOST_F32, g.HOST_ODD, g.HOST_FRESH_SEED = engine.f32, engine.odd, engine.fresh_seed
        lua.execute(RUN_CHUNK, engine.bseek)
        return lua
    host.new_runtime, host.load, host.run = whole(new_luajit_runtime), whole(host.load), _only_checked(whole(host.run))


class _Finder:
    """An import finder that calls `patch` on the host as soon as the module is loaded."""

    def find_spec(self, name, path=None, target=None):
        if name != HOST:
            return None
        later = sys.meta_path[sys.meta_path.index(self) + 1:]  # gamelab.no_battle has one, too
        spec = next(filter(None, (f.find_spec(name, path, target) for f in later)), None)
        if spec:
            load = spec.loader.exec_module

            def exec_module(module):
                load(module)
                patch(module)
            spec.loader.exec_module = exec_module
        return spec


def install():
    global _at_import
    _at_import = selected()
    if _at_import:
        sys.meta_path.insert(0, _Finder())
