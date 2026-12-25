"""What a function of the client's own Lua sends, without sending it (OPT-72).

Why: a reviewed request (`gamelab.client.screens`) is only as good as the client code it was read from, and that code
changes with a game update. This runs the hosted client (`HostedRpc`) on a `MemoryTransport`, puts recorders in place of
`ed.Rpc.Send`, `SendAsync` and `Notify` (the three public senders, all into `ed.Rpc._send`: READ IN CODE, WORK/decompiled
hu_game_base.lua 12571-12611), calls a sender and returns what it asked to send. No tick runs, so the client never
connects; the transport also refuses every frame.

    p = Probe(pool)                                       # one Lua runtime, about 2 s
    p.emit("HeroGemProxy.OpenPanel")                      # [Sent(how="Send", module="gem", body={"openPanel": {}})]
    p.digest(("HeroGemProxy.OpenPanel", "HeroGemProxy._send"))   # 16 hex characters
    p.holders(("openPanel",))                             # {"openPanel": ["AbyssProxy.ReqAbyssOpenPanel", ...]}

- A name is `Class.function`, the class a field of `ed`. The receiver is the client's own proxy (`ed.Mvc.GetProxy`), or
  for a class that cannot be built without a UI an empty object of the class. A probe leaves no trace on it:
  `MallNet.ReqGoods` sets a lock that only a reply takes off, and a second call would send nothing.
- `ed.lockClick` / `unlockClick` do nothing here: they are the UI's click lock and fail without its view (MEASURED,
  `HeroGemProxy._send`).
- A digest is over `string.dump(f, true)` (no debug information) without the two line numbers that every function in
  it still carries (`without_lines`): where a function stands in its file does not change what it does. Everything
  else counts: instructions, constants, upvalue descriptions, parameters and the functions written inside `f` (its
  reply handler). Functions it calls are not in its dump, and are named beside it; nor are the values of its upvalues
  (a local function or table of the file), so a change there is not seen. MEASURED over 109 functions of
  hot-update 1463096 that the shipped pack and 1479368 have too: with the line numbers 0 of 109 were equal in either
  pack, without them 107 of 109 in the shipped pack and 105 of 109 in 1479368.
- `without_lines` reads the dump strictly: another header or version, a constant of an unknown type, debug information
  or a byte left over raises `ProbeError`, never a digest.
- A sender that fails, or does not return within `STEPS` instructions, gives `ProbeError`.
shortcut: the pack is the one the hosted runtime loads (`host.igame_dir()`); the caller chooses it before the start.
"""
import hashlib
import struct
from typing import NamedTuple

from lupa.lua54 import LuaError

from gamelab.client.hosted import HostedRpc
from gamelab.client.transport import MemoryTransport
from gamelab.sim import host

STEPS = 5_000_000   # Lua instructions one probed call may take


class ProbeError(Exception):
    pass


class Sent(NamedTuple):
    how: str       # Send, SendAsync or Notify
    module: str
    body: dict


GLUE = r"""
PROBE_SENT = {}
local function plain(v, depth)   -- strings cross to Python as hex (they may be bytes)
  if type(v) == 'string' then return 's' .. HX(v) end
  if type(v) ~= 'table' then
    if type(v) == 'function' or type(v) == 'userdata' then return 'x' .. type(v) end
    return v
  end
  if depth > 20 then error('probe: a body nested deeper than 20') end
  local o = {}
  for k, x in pairs(v) do o[k] = plain(x, depth + 1) end
  return o
end
for _, how in ipairs({'Send', 'SendAsync', 'Notify'}) do
  ed.Rpc[how] = function(_, module, body)
    PROBE_SENT[#PROBE_SENT + 1] = {how, tostring(module), plain(body or {}, 0)}
  end
end
ed.lockClick = function() end
ed.unlockClick = function() end
function PROBE_FN(class, name)
  local c = rawget(ed, class)
  local f = type(c) == 'table' and c[name]
  return type(f) == 'function' and f or nil
end
function PROBE_CALL(class, name, steps, args, n)
  local c, f = rawget(ed, class), PROBE_FN(class, name)
  PROBE_SENT = {}
  debug.sethook(function() error('probe: too many instructions') end, '', steps)
  local ok, err = pcall(function()
    local built, self = pcall(ed.Mvc.GetProxy, c)
    if not built or type(self) ~= 'table' then self = setmetatable({}, c) end
    PROBE_SENT = {}              -- what a constructor sends is not the sender's
    f(setmetatable({}, {__index = self}), table.unpack(args, 1, n))   -- what it sets on itself is gone after the call
  end)
  debug.sethook()
  return PROBE_SENT, not ok and (tostring(err):match('^[^\n]*') or '?') or nil
end
function PROBE_DUMP(class, name) return HX(string.dump(PROBE_FN(class, name), true)) end
function PROBE_HOLDERS(words)
  local out = {}
  for class, c in next, ed do
    if type(class) == 'string' and type(c) == 'table' then
      for name, f in next, c do
        if type(name) == 'string' and type(f) == 'function' then
          local ok, d = pcall(string.dump, f, true)   -- a C function has no dump
          if ok then
            for word, constant in pairs(words) do
              if d:find(constant, 1, true) then out[#out + 1] = {word, class .. '.' .. name} end
            end
          end
        end
      end
    end
  end
  return out
end
"""


# What precedes the main function of a Lua 5.4 dump on this runtime: signature, version, format, LUAC_DATA, the sizes of an
# instruction, an integer and a number, then the integer 0x5678 and the number 370.5 (lundump.c `checkHeader`).
HEADER = b"\x1bLua\x54\x00\x19\x93\r\n\x1a\n\x04\x08\x08" + (0x5678).to_bytes(8, "little") + struct.pack("<d", 370.5)


def without_lines(dump):
    """A stripped Lua 5.4 function dump without `linedefined` and `lastlinedefined`, nested functions included."""
    if not dump.startswith(HEADER):
        raise ProbeError("not a Lua 5.4 dump of this runtime")
    pos, out = len(HEADER), bytearray()

    def take(n):
        nonlocal pos
        part = dump[pos:pos + n]
        if len(part) != n:
            raise ProbeError("the dump ends early")
        pos += n
        out.extend(part)
        return part

    def number(keep=True):   # 7 bits a byte, the most significant first; the last byte has bit 0x80
        n, start = 0, len(out)
        while True:
            b, = take(1)
            n = n << 7 | b & 0x7F
            if b & 0x80:
                break
        if not keep:
            del out[start:]
        return n

    def string():
        n = number()   # the length + 1; 0 is no string
        if n:
            take(n - 1)

    def function():
        if number():
            raise ProbeError("the dump has a source name: not stripped")
        number(keep=False)
        number(keep=False)
        take(3)                      # parameters, vararg, stack size
        take(4 * number())           # instructions
        for _ in range(number()):    # constants
            kind, = take(1)
            if kind in (0x03, 0x13):         # integer, float
                take(8)
            elif kind in (0x04, 0x14):       # short and long string
                string()
            elif kind not in (0x00, 0x01, 0x11):   # nil, false, true
                raise ProbeError(f"a constant of unknown type {kind:#x}")
        take(3 * number())           # upvalue descriptions
        for _ in range(number()):
            function()
        if any([number() for _ in range(4)]):   # line info, absolute line info, local names, upvalue names
            raise ProbeError("the dump has debug information: not stripped")

    take(1)                          # the main function's upvalue count
    function()
    if pos != len(dump):
        raise ProbeError(f"{len(dump) - pos} bytes left over after the dump")
    return bytes(out)


def _constant(word):
    """How Lua 5.4 dumps a short string constant: its length + 1 as a varint whose last byte has bit 0x80, its bytes."""
    if not 0 < len(word) < 40:
        raise ValueError(f"not a short constant: {word!r}")
    return bytes([(len(word) + 1) | 0x80]) + word.encode()


def _body(v):
    """A recorded body as Python: `{}` for an empty table, text for strings (`bytes` when they are not UTF-8)."""
    if isinstance(v, str):
        if v[0] == "x":
            return f"<{v[1:]}>"
        raw = bytes.fromhex(v[1:])
        try:
            return raw.decode()
        except UnicodeDecodeError:
            return raw
    if isinstance(v, list):
        return [_body(x) for x in v] if v else {}
    if isinstance(v, dict):
        return {k: _body(x) for k, x in v.items()}
    return v


class Probe:
    def __init__(self, pool, transport=None):
        """`pool`: the descriptor pool of the pack the runtime loads. Only a `MemoryTransport` is accepted: the probed
        code is the client's, called out of its place, and must never reach a server."""
        transport = MemoryTransport() if transport is None else transport
        if type(transport) is not MemoryTransport:
            raise ProbeError(f"a probe runs only on a MemoryTransport, not {type(transport).__name__}")
        transport.allowed_ids = frozenset()
        self.transport = transport
        self.lua = HostedRpc(transport, bytes(16), bytes(16), lambda: 0.0, pool=pool)._lua
        host.trusted(self.lua, GLUE)

    def _name(self, name):
        cls, _, fn = name.partition(".")
        if self.lua.globals().PROBE_FN(cls, fn) is None:
            raise ProbeError(f"the client has no function {name}")
        return cls, fn

    def emit(self, sender, args=()):
        """What `sender(args...)` asks to send, in order: [Sent]. `ProbeError` when it fails."""
        cls, fn = self._name(sender)
        lua_args = [self.lua.table_from(a, recursive=True) if isinstance(a, (dict, list)) else a for a in args]
        try:
            sent, err = self.lua.globals().PROBE_CALL(cls, fn, STEPS, self.lua.table_from(lua_args), len(lua_args))
        except LuaError as e:
            raise ProbeError(f"{sender}: {str(e).splitlines()[0]}") from None
        if err is not None:
            raise ProbeError(f"{sender}: {err}")
        return [Sent(how, module, _body(body)) for how, module, body in map(host.to_py, sent.values())]

    def digest(self, names):
        """16 hex characters over the bytecode of the named functions, without line numbers, in the order given."""
        h = hashlib.sha256()
        for name in names:
            code = without_lines(bytes.fromhex(self.lua.globals().PROBE_DUMP(*self._name(name))))
            h.update(f"{name}\0{len(code)}\0".encode() + code)
        return h.hexdigest()[:16]

    def holders(self, words):
        """{word: sorted names of the functions of `ed`'s classes that hold it as a string constant}."""
        out = {w: [] for w in words}
        table = self.lua.table_from({w: _constant(w) for w in out})
        for pair in self.lua.globals().PROBE_HOLDERS(table).values():
            out[pair[1]].append(pair[2])
        return {w: sorted(names) for w, names in out.items()}
