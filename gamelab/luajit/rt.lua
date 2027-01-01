-- The Lua 5.4 library on LuaJIT 2.1, and the helpers that the translator's output calls.
-- Arguments: compile(chunk name, address, length, is_text) gives the absolute path of LuaJIT code, or an error; the helpers' names.
-- Numbers are doubles here, so integers are exact up to 2^53.
local compile, HELPERS = ...
local ffi, bit, tnew = require 'ffi', require 'bit', require 'table.new'
ffi.cdef [[
  double fmod(double, double); double pow(double, double); double atan2(double, double);
  double log2(double); double log10(double); double log(double);
]]
local C = ffi.C
local G, type, select, next, error, tonumber = _G, type, select, next, error, tonumber
local getmetatable, native_tostring, native_unpack, native_ipairs = getmetatable, tostring, unpack, ipairs
local floor, format, concat = math.floor, string.format, table.concat
local tobit, lshift, rshift = bit.tobit, bit.lshift, bit.rshift
local byte, char = string.byte, string.char
local P32, P53, P63 = 2^32, 2^53, 2^63
local I64, U64 = ffi.typeof 'int64_t', ffi.typeof 'uint64_t'
local bseek, grow = table.bseek, table.grow  -- from our patches; no program may see them
if not (bseek and grow) then error('this LuaJIT was built without our patches') end
table.bseek, table.grow = nil, nil
if #setmetatable({}, {__len = function() return 7 end}) ~= 7 then error('LuaJIT must be built with LUAJIT_ENABLE_LUA52COMPAT') end

-- 1. Operators ---------------------------------------------------------------------------------------------------------------------

local H = {tnew = tnew}

-- An integer by the integer 0 is an error in Lua 5.4; by a float 0 it is not. Here both zeros are one number, so every whole number by a
-- zero without a sign is an error: better a loud end than an infinity that Lua 5.4 would not have made.
local function by_zero(a, b, message)
  if 1 / b > 0 and floor(a) == a and a - a == 0 then error(message, 3) end
end

function H.mod(a, b)
  local q = floor(a / b)
  if a < P53 and a > -P53 and b < P53 and b > -P53 and floor(a) == a and floor(b) == b and b ~= 0 then
    return a - q * b + 0  -- + 0: an integer has no -0
  end
  if b == 0 then by_zero(a, b, "attempt to perform 'n%0'") end
  local m = C.fmod(a, b)
  if m * b < 0 then m = m + b end
  return m
end

function H.idiv(a, b)
  if b == 0 then by_zero(a, b, 'attempt to divide by zero') end
  return floor(a / b)
end

-- LuaJIT's own `^` multiplies for whole exponents, which gives another last bit than C's pow.
function H.pow(a, b)
  if b == 2 then return a * a end
  return C.pow(a, b)
end

-- A number as text: whole ones as Lua 5.4 writes integers.
local function number_text(x)
  if x == 0 then return '0' end
  if (x >= 1e14 or x <= -1e14) and floor(x) == x and x < P63 and x >= -P63 then return format('%.0f', x) end
  return native_tostring(x)
end

function H.T(x)
  if type(x) == 'number' then return number_text(x) end
  return x
end

-- LuaJIT's bit operations are of 32 bits. Wider numbers are cut into two halves.
local function wide(op)
  return function(a, b)
    local x, y = tobit(a), tobit(b)
    if x == a and y == b then return op(x, y) end
    if type(a) == 'string' then a = tonumber(a) end
    if type(b) == 'string' then b = tonumber(b) end
    if floor(a) ~= a or floor(b) ~= b then error('number has no integer representation', 2) end
    local ah, bh = floor(a / P32), floor(b / P32)
    -- floor changes nothing, but without it a trace has `tobit(a) - tobit(ah * P32)`, and `tobit` is only right below 2^51
    local low = op(tobit(floor(a - ah * P32)), tobit(floor(b - bh * P32)))
    if low < 0 then low = low + P32 end
    return op(tobit(ah), tobit(bh)) * P32 + low
  end
end
H.band, H.bor, H.bxor = wide(bit.band), wide(bit.bor), wide(bit.bxor)
function H.bnot(a) return -1 - a end

local shr
local function shl(a, n)
  if n < 0 then return shr(a, -n) end
  if n >= 64 then return 0 end
  local r = a * 2 ^ n
  if r < P53 and r > -P53 then return r end
  return tonumber(lshift(I64(a), n))
end
function shr(a, n)
  if n < 0 then return shl(a, -n) end
  if n >= 64 then return 0 end
  if a >= 0 then return floor(a / 2 ^ n) end
  return tonumber(ffi.cast(I64, rshift(ffi.cast(U64, I64(a)), n)))
end
H.shl, H.shr = shl, shr

-- The step of a `for` that is no constant.
function H.step(x)
  if x == 0 or type(x) == 'string' and tonumber(x) == 0 then error("'for' step is zero", 2) end
  return x
end

-- The items base + 1... of a constructor. The array part first gets their exact number, as SETLIST does: its size decides the
-- order of `pairs` and `#` of a table with holes.
function H.setlist(t, base, ...)
  local n = select('#', ...)
  if n == 0 then return end
  grow(t, base + n)
  if n == 1 then t[base + 1] = (...) return end
  local v = {...}
  for i = 1, n do t[base + i] = v[i] end
end

-- The one product of integers that wraps at 64 bits is the square of the seed in the game's generator (ed.rand), and only the first
-- after a seed was set: later the seed is a float.
local fresh = false
function H.mulw(a, b)
  if not fresh then return a * b end
  fresh = false
  return tonumber(I64(a) * I64(b))
end
function H.fresh_seed() fresh = true end

-- 2. Libraries ---------------------------------------------------------------------------------------------------------------------

function math.tointeger(x)
  if type(x) == 'string' then x = tonumber(x) end
  if type(x) == 'number' and floor(x) == x and x < P63 and x >= -P63 then return x end
  return nil
end
function math.type(x)
  if type(x) ~= 'number' then return nil end
  return floor(x) == x and x - x == 0 and 'integer' or 'float'
end
math.maxinteger, math.mininteger = P63, -P63
function math.fmod(a, b) return C.fmod(a, b) end
function math.atan(y, x) return C.atan2(y, x or 1) end
function math.log(x, b)
  if not b then return C.log(x) elseif b == 2 then return C.log2(x) elseif b == 10 then return C.log10(x) end
  return C.log(x) / C.log(b)
end
function math.ult(a, b)
  if (a < 0) == (b < 0) then return a < b end
  return b < 0
end

function tostring(...)
  local x = ...
  if type(x) == 'number' then return number_text(x) end
  return native_tostring(...)
end

function ipairs(t)
  if type(t) == 'table' and not getmetatable(t) then return native_ipairs(t) end
  if t == nil then error("bad argument #1 to 'ipairs' (table expected, got nil)", 2) end
  return function(s, i)  -- 5.4 respects __index
    i = i + 1
    local v = s[i]
    if v ~= nil then return i, v end
  end, t, 0
end

function table.pack(...)
  local n = select('#', ...)
  local t = tnew(n, 1)
  H.setlist(t, 0, ...)
  t.n = n
  return t
end

function table.unpack(t, i, j)
  i, j = i or 1, j or #t
  if type(t) == 'table' and not getmetatable(t) then return native_unpack(t, i, j) end
  local v = {}
  for k = i, j do v[k - i + 1] = t[k] end
  return native_unpack(v, 1, j - i + 1)
end

function table.insert(t, ...)
  local e, n = #t + 1, select('#', ...)
  if n == 1 then t[e] = (...) return end
  if n ~= 2 then error("wrong number of arguments to 'insert'", 2) end
  local pos, v = ...
  if pos < 1 or pos > e then error("bad argument #2 to 'insert' (position out of bounds)", 2) end
  for i = e, pos + 1, -1 do t[i] = t[i - 1] end
  t[pos] = v
end

function table.remove(t, pos)
  local size = #t
  if pos == nil then
    pos = size
  elseif size + 1 ~= pos and (pos < 1 or pos > size + 1) and not (size == 0 and pos == 0) then
    error("bad argument #2 to 'remove' (position out of bounds)", 2)
  end
  local v = t[pos]
  while pos < size do
    t[pos] = t[pos + 1]
    pos = pos + 1
  end
  t[pos] = nil
  return v
end

-- LuaJIT's own makes keys for the nils that it moves.
function table.move(a, f, e, t, b)
  b = b or a
  if e < f then return b end
  if t > e or t <= f or b ~= a then
    for i = f, e do b[i + t - f] = a[i] end
  else
    for i = e, f, -1 do b[i + t - f] = a[i] end
  end
  return b
end

function table.concat(t, sep, i, j)
  i, j = i or 1, j or #t
  local plain = not getmetatable(t)
  local v  -- a copy, made when an item is no string yet
  for k = i, j do
    local x = t[k]
    if not v and (type(x) == 'number' or not plain) then
      v = {}
      for q = i, k - 1 do v[q] = t[q] end
    end
    if type(x) == 'number' then x = number_text(x) end
    if v then v[k] = x end
  end
  return concat(v or t, sep or '', i, j)
end

-- ltablib.c's auxsort, step by step: equal elements must end where 5.4 puts them.
local function default_lt(a, b) return a < b end
local function pivot(lo, up)
  if up - lo <= 100 then return floor((lo + up) / 2) end
  -- shortcut: 5.4 mixes in clock and time after an unbalanced partition of a large table; its result is not repeatable then either
  return lo + floor((up - lo) / 4)
end
local function auxsort(a, lo, up, lt)
  while lo < up do
    if lt(a[up], a[lo]) then a[lo], a[up] = a[up], a[lo] end
    if up - lo == 1 then return end
    local p = pivot(lo, up)
    if lt(a[p], a[lo]) then a[p], a[lo] = a[lo], a[p]
    elseif lt(a[up], a[p]) then a[p], a[up] = a[up], a[p] end
    if up - lo == 2 then return end
    local pv = a[p]
    a[p], a[up - 1] = a[up - 1], pv
    local i, j = lo, up - 1
    while true do
      i = i + 1
      while lt(a[i], pv) do
        if i == up - 1 then error('invalid order function for sorting', 3) end
        i = i + 1
      end
      j = j - 1
      while lt(pv, a[j]) do
        if j < i then error('invalid order function for sorting', 3) end
        j = j - 1
      end
      if j < i then break end
      a[i], a[j] = a[j], a[i]
    end
    a[up - 1], a[i] = a[i], a[up - 1]
    if i - lo < up - i then
      auxsort(a, lo, i - 1, lt)
      lo = i + 1
    else
      auxsort(a, i + 1, up, lt)
      up = i - 1
    end
  end
end
function table.sort(t, lt)
  local n = #t
  if n > 1 then auxsort(t, 1, n, lt or default_lt) end
end

-- Only the formats that the host and the game use.
local PACK = {
  f = {ffi.new 'float[1]', 4}, d = {ffi.new 'double[1]', 8}, i8 = {ffi.new 'int64_t[1]', 8},
  i4 = {ffi.new 'int32_t[1]', 4}, I4 = {ffi.new 'uint32_t[1]', 4},
}
local function packed(f)
  local p = PACK[f:gsub('^<', '')]
  if not p then error('LuaJIT engine: string.pack format ' .. f .. ' is not supported', 3) end
  return p[1], p[2]
end
function string.pack(f, x)
  local cell, size = packed(f)
  cell[0] = x
  return ffi.string(cell, size)
end
function string.unpack(f, s)
  local cell, size = packed(f)
  if #s < size then error("bad argument #2 to 'unpack' (data string too short)", 2) end
  ffi.copy(cell, s, size)
  return tonumber(cell[0]), size + 1
end

utf8 = {charpattern = '[%z\1-\127\194-\253][\128-\191]*'}
-- The character at byte i and its length; nil when it is not valid.
local function decode(s, i)
  local c = byte(s, i)
  if not c then return nil end
  if c < 128 then return c, 1 end
  local n = c >= 240 and 4 or c >= 224 and 3 or c >= 194 and 2 or nil
  if not n or c > 247 then return nil end
  local v = c - (n == 4 and 240 or n == 3 and 224 or 192)
  for k = 1, n - 1 do
    local d = byte(s, i + k)
    if not d or d < 128 or d > 191 then return nil end
    v = v * 64 + d - 128
  end
  if v > 0x10FFFF or v >= 0xD800 and v <= 0xDFFF or n == 3 and v < 0x800 or n == 4 and v < 0x10000 then return nil end
  return v, n
end
function utf8.codes(s)
  return function(_, i)
    if i > 0 then
      local _, n = decode(s, i)
      i = i + n
    else
      i = 1
    end
    if i > #s then return nil end
    local v = decode(s, i)
    if not v then error('invalid UTF-8 code', 2) end
    return i, v
  end, s, 0
end
function utf8.char(...)
  local o = {}
  for k = 1, select('#', ...) do
    local v = (select(k, ...))
    local low, mid, high = 128 + v % 64, 128 + floor(v / 64) % 64, 128 + floor(v / 4096) % 64
    if v < 128 then o[k] = char(v)
    elseif v < 0x800 then o[k] = char(192 + floor(v / 64), low)
    elseif v < 0x10000 then o[k] = char(224 + floor(v / 4096), mid, low)
    else o[k] = char(240 + floor(v / 262144), high, mid, low) end
  end
  return concat(o)
end
function utf8.len(s, i, j)
  i, j = i or 1, j or -1
  if i < 0 then i = #s + i + 1 end
  if j < 0 then j = #s + j + 1 end
  local n = 0
  while i <= j do
    local v, size = decode(s, i)
    if not v then return nil, i end
    i = i + size
    n = n + 1
  end
  return n
end
function utf8.codepoint(s, i, j)
  i = i or 1
  if i < 0 then i = #s + i + 1 end
  j = j or i
  if j < 0 then j = #s + j + 1 end
  if i < 1 or j > #s then error("bad argument to 'codepoint' (out of bounds)", 2) end
  local o = {}
  while i <= j do
    local v, size = decode(s, i)
    if not v then error('invalid UTF-8 code', 2) end
    o[#o + 1] = v
    i = i + size
  end
  return native_unpack(o)
end

local getinfo = debug.getinfo
function debug.getinfo(a, b, c)  -- LuaJIT has no fields r and t
  if type(a) == 'thread' then return getinfo(a, b, (c or 'nSlu'):gsub('[rt]', '')) end
  if type(a) == 'number' then a = a + 1 end
  return (getinfo(a, ((b or 'nSlu'):gsub('[rt]', ''))))
end

local gc = collectgarbage
function collectgarbage(o, x)
  if o == 'generational' or o == 'incremental' then return 'incremental' end
  if o == 'isrunning' then return true end
  return gc(o or 'collect', x or 0)
end

-- 3. For the host ------------------------------------------------------------------------------------------------------------------

local f4 = ffi.new 'float[1]'
function H.f32(x)
  f4[0] = x
  return tonumber(f4[0])
end
-- Rounding to odd: when the last bit of `s` is 0, its neighbour, away from zero (`up`) or towards it.
local bits = ffi.new 'union { double d; int64_t i; int32_t w[2]; }'
function H.odd(s, up)
  bits.d = s
  if bit.band(bits.w[0], 1) == 0 then bits.i = bits.i + (up and 1 or -1) end
  return bits.d
end
-- The game's binary search, in C where it can be (-1: not a plain table of numbers).
function H.bseek(original)
  return function(t, v)
    local r = bseek(t, v)
    if r > 0 then return r elseif r == 0 then return nil end
    return original(t, v)
  end
end

-- 4. load --------------------------------------------------------------------------------------------------------------------------

local loadstring, io_open = loadstring, io.open
local helpers = {}
for h in HELPERS:gmatch '[^,]+' do helpers[#helpers + 1] = H[h] or error('no helper ' .. h) end

function load(chunk, name, mode, ...)
  if type(chunk) == 'function' then
    local parts = {}
    while true do
      local s = chunk()
      if not s or s == '' then break end
      parts[#parts + 1] = s
    end
    chunk = concat(parts)
  end
  local env = G
  if select('#', ...) > 0 then env = (...) end
  local text = byte(chunk) ~= 27
  if mode == 't' and not text or mode == 'b' and text then
    return nil, ("attempt to load a %s chunk (mode is '%s')"):format(text and 'text' or 'binary', mode)
  end
  name = name or chunk
  -- the address: lupa would decode the bytes as text
  local path = compile(name, tonumber(ffi.cast('uintptr_t', ffi.cast('const char *', chunk))), #chunk, text)
  if byte(path) ~= 47 then return nil, path end  -- no '/'
  local file = io_open(path, 'rb')
  file:seek('set', 32)  -- the hash, which `compile` has checked
  local code = file:read '*a'
  file:close()
  local f, e = loadstring(code, name)
  if not f then return nil, e end
  return f(env, native_unpack(helpers))
end

-- 5. What Lua 5.4 does not have ----------------------------------------------------------------------------------------------------

package.searchers = package.loaders
H.jit = jit
for _, n in native_ipairs {'bit', 'jit', 'ffi', 'table.new', 'table.clear', 'jit.opt', 'jit.util', 'jit.profile', 'string.buffer'} do
  package.loaded[n], package.preload[n] = nil, nil
end
for _, n in native_ipairs {'bit', 'jit', 'loadstring', 'setfenv', 'getfenv', 'unpack', 'module', 'gcinfo', 'newproxy'} do G[n] = nil end
table.getn, table.maxn, string.gfind = nil, nil, nil
_VERSION = 'Lua 5.4'
return H
