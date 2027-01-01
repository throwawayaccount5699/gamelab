"""gamelab.luajit without game data: small Lua programs of our own on Lua 5.4 and, translated, on LuaJIT, and the switch.

The programs need a build (`python -m tools.luajit_build`) and are skipped without one. The rest runs everywhere; the translator's
source is compiled where there is Rust."""
import importlib.metadata
import json
import os
import random
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from gamelab import luajit
from tests import luajit_fuzz
from tools import luajit_build

ROOT = Path(__file__).resolve().parent.parent

HEAD = "local OUT = {} local function p(...) local t = table.pack(...) for i = 1, t.n do t[i] = tostring(t[i]) end OUT[#OUT + 1] = table.concat(t, ' ') end\n"
CASES = {
 'integers': "for _, a in ipairs{7, -7, 0, 123456789012} do for _, b in ipairs{3, -3, 5} do p(a, b, a // b, a % b, a * b, a - b) end end",
 'float mod': "for i = 1, 300 do local a, b = math.sin(i) * 10 ^ (i % 14), math.cos(i) * 7 p(string.format('%.17g', a % b)) end p(string.format('%.17g', 5.5 % math.huge), string.format('%.17g', -5.5 % math.huge))",
 'bits': "for _, a in ipairs{5, -5, 4294967296 + 7, -123456789, 1 << 45} do for _, b in ipairs{3, -2, 1 << 40, 255} do p(a & b, a | b, a ~ b, ~a) end for n = 0, 7 do p(a >> n + 12, a << n) end end",
 'pow': "p(3 ^ 2 == 9, 2 ^ 0.5 == math.sqrt(2)) for i = 1, 50 do p(string.format('%.17g', (i * 0.37) ^ (i * 0.11))) end",
 'a square by a local': "local function f(a) a = a + 1 local e = 2 return a ^ e end local function g(a) a = a + 1 local e = 2.0 return a ^ e end p(f(4) == 25, g(5) == 36) for i = 1, 200 do p(f(i * 0.37) == (i * 0.37 + 1) * (i * 0.37 + 1)) end",
 'a square after 260 constants': "local function f(a) local t = {" + ', '.join(f"'k{i}'" for i in range(260)) + "} a = a + 1 return a ^ 2, #t end local x, n = f(4) p(x == 25, n)",
 'the square of a call': "local n = 0 local function tick() n = n + 1 return n + 2 end local function f() local x = tick() local e = 2 return x ^ e end p(f() == 9, n) p(f() == 16, n)",
 'a method past the last local': 'local o = {n = 7} function o.m(s, x) return s.n + x end local b = {o = o} local function f(b, g, ...) ' + ''.join(f'local a{i} = {i} ' for i in range(190))
                                 + 'return g(' + '1, ' * 30 + 'b.o:m(5)) end p(f(b, function(...) return (select(31, ...)) end))',
 'text': "p(12 .. '', -0 .. 'x', 0 * -3 .. '', 99999999999999 .. '', 123456789012345678 // 1000 .. '', 1.5 .. 'y') p(tostring(2 ^ 53 | 0), #('a' .. 1 .. 2), -(3) .. 'z')",
 'sort': "local s = 7 local function r() s = s * 48271 % 16777213 return s end for n = 1, 90 do local t = {} for i = 1, n do t[i] = {r() % 5, i} end table.sort(t, function(a, b) return a[1] < b[1] end) local o = {} for i = 1, n do o[i] = t[i][1] .. ':' .. t[i][2] end p(table.concat(o, ' ')) end",
 'closures': "local f = {} for i = 1, 5 do local x = i * 10 f[#f + 1] = function(d) x = x + (d or 0) return x + i end f[#f + 1] = function() return x end end for i = 1, 10, 2 do f[i](i) p(f[i](), f[i + 1]()) end "
             "local n = 0 local function inc() n = n + 1 return n end inc() inc() p(n) local function fib(k) return k < 2 and k or fib(k - 1) + fib(k - 2) end p(fib(20)) local w = {} local k = 0 while k < 4 do k = k + 1 local z = k w[k] = function() z = z + 1 return z end if k == 3 then break end end p(w[1](), w[1](), w[2](), w[3]())",
 'closures in hot loops': "local s = 0 for i = 1, 20000 do local a, b = i, i % 7 local f = function(x) return a + b + x end s = s + f(1) end p(s) local t = {} for i = 1, 20000 do t[i % 10 + 1] = function() return i end end for i = 1, 10 do p(t[i]()) end",
 'negative and huge keys': "local t = {1, 2, 3} for i = 1, 5000 do local k = i % 2 == 0 and -i or i * 1000033 t[k] = (t[k] or 0) + i end local s = 0 for i = 1, 5000 do local k = i % 2 == 0 and -i or i * 1000033 s = s + t[k] end p(s, #t)",
 'calls': "local function v(...) return ... end local function c(...) return select('#', ...) end p(c(v()), c(v(1, nil, nil)), c(1, v(2, 3)), c((v(1, 2)))) local t = {v(1, 2), v(3, 4)} p(#t, t[3]) local o = {n = 1} function o:m(a, ...) return self.n + a, ... end p(o:m(2, 3, 4)) p(pcall(error, 'x', 0)) p(select(-1, 1, 2, 3)) "
          "local q = {v(5, nil, 7)} p(q[1], q[2], q[3]) p((function(...) local a, b = ... return b, a end)(1, 2))",
 'order of evaluation': "local L = {} local function a(x) L[#L + 1] = x return x end local t = {} t[a(1)] = a(2) + a(3) * a(4) p(a(5) < a(6), a(7) .. a(8), ({a(9), k = a(10)}).k) p(table.concat(L, ',')) local x = 1 local function set() x = 5 return 1 end p(x + set(), x) local y = {z = 1} local old = y.z y.z = 2 p(old, y.z)",
 'conditions': "for _, a in ipairs{1, 0, '', false} do for _, b in ipairs{2, false} do p(a and b, a or b, not a == b, (a and 1 or 2) == 1) end end local n = 0 for i = 10, 1, -3 do n = n + i goto c do n = 0 end ::c:: end p(n) for i = 1, 3 do for j = 1, 3 do if j == 2 then goto o end p(i, j) end ::o:: end repeat local q = n n = n - 1 until q < 5 p(n) for x = 0, 1, 0.25 do p(x * 4 // 1 | 0) end",
 'metatables': "local M = {__index = function(t, k) return k .. '!' end, __len = function() return 42 end, __call = function(s, a) return a end, __add = function(a, b) return 'add' end, __eq = function() return true end, __lt = function() return true end, __concat = function() return 'cat' end, __pairs = function() return function(_, k) if not k then return 1, 2 end end end} "
               "local a, b = setmetatable({}, M), setmetatable({}, M) p(a.x, #a, a(3), a + 1, 1 + a, a == b, a < b, a .. 'x') for k, v in pairs(a) do p(k, v) end p(rawlen(a), table.unpack(setmetatable({}, {__index = function(_, i) return i * 2 end}), 1, 3)) for i, v in ipairs(setmetatable({}, {__index = function(_, i) if i < 4 then return i end end})) do p(i, v) end",
 'table library': "local t = {} for i = 1, 9 do table.insert(t, i) end table.insert(t, 3, 'x') p(table.remove(t), table.remove(t, 1), table.concat(t, ',')) p(table.unpack({1, 2, 3}, 2)) p(table.concat({1, 2.5, 'a'}, '-')) p(#table.pack(1, nil, 3), table.remove({})) p(pcall(table.insert, {1}, 5, 1) == false) table.move(t, 1, 3, 5) p(table.concat(t, ','))",
 'math': "p(math.tointeger(3.0), math.tointeger(3.5), math.type(1.5), math.floor(-3.5), math.ceil(3.2), math.max(1, 5, 3), math.abs(-4), math.fmod(-7, 3) | 0) p(string.format('%.17g %.17g %.17g', math.atan(1, -2), math.log(8, 2), math.log(7, 3)), math.ult(1, -1))",
 'utf8 and strings': "for c, v in utf8.codes('aé中😀') do p(c, v) end p(utf8.char(97, 233, 20013, 128512), utf8.len('aé中'), utf8.codepoint('é')) p(('x'):rep(3, '-'), ('a,b'):gsub(',', ';'), ('%d %5.2f %s'):format(3, 2.5, 'q'), ('abc'):byte(2)) p(string.unpack('<i4', string.pack('<i4', -5)))",
 'many upvalues': ''.join(f'local a{i} = {i} ' for i in range(120)) + 'local f = function() a7 = a7 + 1 return ' + '+'.join(f'a{i}' for i in range(120)) + ' end a119 = 0 p(f(), f(), a7)',
 'many registers': 'local function f() ' + ''.join(f'local a{i} = {i} ' for i in range(190)) + 'local g = function() return a5 + a188 end a188 = 1000 return ' + '+'.join(f'a{i}' for i in range(190)) + ', g() end p(f())',
 'long function': 'local t = {} ' + ''.join(f't[{i}] = "k{i}" t.x{i} = {i} ' for i in range(1, 9000)) + 'local n = 0 for k, v in pairs(t) do n = n + 1 end p(n, #t, t.x77, t[8999])',
 'constructors': "local function n() return nil, 1 end local a = {x = 1, y = {2, 3, {z = n()}}, n(), 4, n()} p(a.x, a.y[2], a.y[3].z, a[1], a[2], a[3], a[4]) local b = {[1.0] = 'f', [2] = 'i'} p(b[1], #b) local c = {} c.self = c p(c.self == c)",
}
FUZZ = """local seed = %d local function r(n) seed = seed * 48271 %% 16777213 return seed %% n end
for round = 1, 400 do
  seed = seed + round * 7919
  local base = seed
  local kind, span, off, t = round %% 6, ({4, 9, 30, 200, 3000})[r(5) + 1], 0
  off = ({0, 0, span // 2, 100000, 5000000000})[r(5) + 1]
  if kind == 0 then t = {} elseif kind == 1 then t = {1, 2, 3} elseif kind == 2 then t = {[5] = 1, [r(9) + 3] = 2, [-7] = 3}
  elseif kind == 3 then t = {[9] = 1} elseif kind == 4 then t = {r(5), [12] = r(5), [6] = 6} else t = {[3] = 1, [2] = 2, [4] = 5, [1] = r(3)} end
  for i = 1, r(60) + 1 do
    local k = r(span) + 1 - off
    if ZERO or k ~= 0 then if r(4) == 0 then t[k] = nil elseif LEN and r(5) == 0 then t[#t + 1] = i else t[k] = i end end
    if r(6) == 0 then for k in pairs(t) do if r(3) == 0 then t[k] = nil end end end
  end
  local o = {} for k, v in pairs(t) do o[#o + 1] = k .. '=' .. v end p(kind, LEN and #t, table.concat(o, ' ')) seed = base
end"""
# Constructors, table functions and holes. No string keys: with them the order and the answers of stock Lua 5.4 itself change from
# run to run, because each runtime hashes strings with another seed.
MIX = """local seed = %d local function r(n) seed = seed * 48271 %% 16777213 return seed %% n end
local function many(n, holes) local v = {} for i = 1, n do if holes and r(3) == 0 then v[i] = nil else v[i] = i end end return table.unpack(v, 1, n) end
local function pass(...) return {...} end
for round = 1, 400 do
  local kind, span, t = ({0,1,2,3,5,7})[r(6)+1], ({4, 9, 17, 40, 200})[r(5) + 1]
  if kind == 0 then t = {} elseif kind == 1 then t = {many(r(12), true)} elseif kind == 2 then t = {7, many(r(9), true)} elseif kind == 3 then t = pass(many(r(20), r(2) == 0))
  elseif kind == 4 then t = table.pack(many(r(9), true)) elseif kind == 5 then t = {1, nil, 3, nil} elseif kind == 6 then t = {n = 1, many(r(5), true)}
  else t = {} for i = 1, r(70) do t[i] = i end end
  local log = {}
  for i = 1, r(80) + 1 do
    local op, k = r(12), r(span) + 1
    if op < 3 then t[k] = i elseif op < 5 then t[k] = nil elseif op == 5 then t[#t + 1] = i elseif op == 6 then t[#t] = nil
    elseif op == 7 then log[#log + 1] = tostring(t[k]) elseif op == 8 then local n = 0 for a in ipairs(t) do n = a end log[#log + 1] = 'i' .. n
    elseif op == 9 then table.insert(t, i) elseif op == 10 then log[#log + 1] = tostring(table.remove(t)) else local s = 0 for q = 1, #t do if t[q] then s = s + q end end log[#log + 1] = 's' .. s end
    if r(3) == 0 then log[#log + 1] = #t end
  end
  local o = {} for k, v in pairs(t) do if type(k) ~= 'string' then o[#o + 1] = (type(k) == 'string' and 0 or tostring(k) .. '=' .. tostring(v)) end end
  p(kind, #t, table.concat(log, ' '), table.concat(o, ' '))
end"""
# Tables with keys that are no integers, too. Their places are chance on both engines, so an answer is right when Lua 5.4 gives it with
# some seed (`answers_of_lua54`), in many fresh runtimes. Each round logs `#`, and the order of `pairs` unless a table is a key: its
# place is its address.
KEYS = """local seed = %d local function r(n) seed = seed * 48271 %% 16777213 return seed %% n end
local function key(i)
  local kind = r(6)
  if kind == 0 then return 'k' .. i elseif kind == 1 then return i %% 2 == 0 elseif kind == 2 then return i + 0.5 elseif kind == 3 then address = true return {} elseif kind == 4 then return -i end
  return ({'name', 'id', 'count', 'x'})[i %% 4 + 1]
end
for round = 1, 300 do
  seed = (%d * 7919 + round * 104729) %% 16777213 + 1
  local t, ks, kind, log = {}, {}, r(8), {}
  address = kind == 3
  if kind == 0 then t = {name = 1} elseif kind == 1 then t = {[true] = 1} elseif kind == 2 then t = {[0.5] = 1} elseif kind == 3 then t = {[{}] = 1}
  elseif kind == 4 then t = {id = 1, 1, nil, 3} elseif kind == 5 then t = {x = nil} elseif kind == 6 then t[key(1)] = 1 end
  if round %% 2 == 0 then t.name = nil t[true] = nil end
  for i = 1, r(14) + 1 do
    local op, k = r(8), r(9) + 1
    if op < 4 then t[k] = i elseif op == 4 then t[k] = nil elseif op == 5 then t[#t + 1] = i
    else local n = r(4) if ks[n] and r(2) == 0 then t[ks[n]] = nil else ks[n] = key(i) t[ks[n]] = i end end
    if r(2) == 0 then log[#log + 1] = #t end
  end
  local o = {} for k in pairs(t) do o[#o + 1] = tostring(k) end
  p(kind, table.concat(log, ' ')) p(kind, #t, address or table.concat(o, ' '))
end"""


def constructors(seed):
    """A program with constructors of many shapes, each with a few more keys after it, some of them in tables that a trace need not make."""
    r = random.Random(seed)
    names = ["name", "id", "count", "x", "y", "pos", "level", "hp", "skill_id", "a_name_of_more_than_forty_characters_is_long_in_5_4"]

    def item():
        kind, value = r.randrange(5), r.choice(["1", "n", "nil", "'s'", "i"])
        return value if kind == 0 else f"[{r.choice([1, 2, 3, 5, 8, 100, 0.5, -1, 'true', 'n'])}] = {value}" if kind < 3 else f"{r.choice(names)} = {value}"

    def store():
        key = r.choice([f".{r.choice(names)}", f"[{r.randrange(1, 9)}]", f"[{r.randrange(50, 99)}]", "[2.5]", "[false]"])
        return f"t{key} = {r.choice(['1', 'i', 'nil', '2'])}"
    shapes = [f"local t = {{{', '.join(item() for _ in range(r.randrange(7)))}}} {' '.join(store() for _ in range(r.randrange(9)))}" for _ in range(150)]
    log = "if i == 60 or i == 9 then local o = {} for k in pairs(t) do o[#o + 1] = tostring(k) end p(#t, table.concat(o, ' ')) end"
    return "local n = 7 " + " ".join(f"for i = 1, 60 do {shape} {log} end" for shape in shapes)


ONE_NODE = {
    "a string": "local t = {name = 1} t[1] = 1 t[2] = 2 t[4] = 4 return #t",
    "true": "local t = {[true] = 1} t[1] = 1 t[2] = 2 t[4] = 4 return #t",
    "a float": "local t = {[0.5] = 1} t[1] = 1 t[2] = 2 t[4] = 4 return #t",
    "a table": "local t = {[{}] = 1} t[1] = 1 t[2] = 2 t[4] = 4 return #t",
    "from size 0": "local t = {} t.name = 1 t[1] = 1 t[2] = 2 t[4] = 4 return #t",
    "a deleted key": "local t = {name = 1} t.name = nil t.id = 2 t[1] = 1 t[2] = 2 t[4] = 4 return #t",
    "a deleted key that comes back": "local t = {name = 1} t.name = nil t.id = 2 t.name = 3 t.id = nil t[1] = 1 t[2] = 2 t[4] = 4 return #t",
    "a deleted object in two nodes": "local t, a, b = {}, {}, {} t[a] = 1 t[2] = 2 t[1] = 3 t[3] = 4 t[b] = 5 t[a] = nil t[4] = 7 t[8] = 8 return #t",
    "from size 0, one key only": "local t = {} t[4] = 4 t[2] = 2 t[1] = 1 return #t",
}
CASES.update({
    "order of float keys": "for n = 1, 40 do local t = {} for i = 1, n do t[(i * 7 % 41 - 20) * 0.37 * 10 ^ (i % 9 * 30 - 120)] = i t[i / 4] = i end t[-2^63] = 1 t[2^70] = 2 t[1/0] = 3 t[-1/0] = 4 "
                           "local o = {} for k, v in pairs(t) do o[#o + 1] = v end p(table.concat(o, ' ')) end",
    "order of integer keys": "local ZERO, LEN = false " + FUZZ % 7,
    "order of integer keys 2": "local ZERO, LEN = false " + FUZZ % 99,
    "order with key 0": "local ZERO, LEN = true " + FUZZ % 5,
    "length with holes": "local ZERO, LEN = false, true " + FUZZ % 3,
    "length with holes 2": "local ZERO, LEN = true, true " + FUZZ % 1234,
    "tables of all kinds": MIX % 77,
    "tables of all kinds 2": MIX % 4242,
})
CASES.update({
    "a step of zero": "local function loop(a, b, c) for i = a, b, c do return i end return 'no round' end for i = 1, 60 do for _, step in ipairs{0, 0.0, -0.0, 1, -1, 0.5, '0', '1'} do "
                      "p(select(2, pcall(loop, 1, 10, step)) == 1, (pcall(loop, 10, 1, step)), (pcall(loop, 1.5, 2, step))) end end "
                      "p((pcall(function() for i = 1, 10, 0 do return i end end)), (pcall(function() for i = 1, 10, 0.0 do return i end end)), (pcall(function(x) for i = 1, 10, 1 - x do return i end end, 1)))",
    "utf8.codepoint from the end": "for _, s in ipairs{'aé中', 'x', ''} do for i = -7, 8 do for j = -7, 8 do local r = table.pack(pcall(utf8.codepoint, s, i, j)) p(i, j, r[1], r[1] and table.concat(r, ' ', 2)) end end end "
                                   "p(utf8.codepoint('aé中', -3), utf8.codepoint('aé中', 1, -1))",
})
# Each in a loop that is compiled also with the options of the simulator (hotloop=3000).
LOOPS = {
    "a key off and on around #": "local t={[1]=1,[2]=2,[3]=3} for i=1,N do t[3]=nil local n=#t t[3]=i acc(n) end",
    "a key on and off around #": "local t={[1]=1,[2]=2,[3]=3} t[3]=nil for i=1,N do t[3]=i local n=#t t[3]=nil acc(n) end",
    "the same in the array part": "local t={1,2,3} for i=1,N do t[3]=nil local n=#t t[3]=i acc(n) end",
    "the same around rawlen": "local t={[1]=1,[2]=2,[3]=3} for i=1,N do t[3]=nil local n=rawlen(t) t[3]=i acc(n) end",
    "the same through another name": "local t={[1]=1,[2]=2,[3]=3} local q={t} for i=1,N do t[3]=nil local n=#q[1] t[3]=i acc(n) end",
    "the same around next": "local t={[1]=1,[2]=2} for i=1,N do t[1]=nil local k=next(t) t[1]=i acc(k) end",
    "the same around concat": "local t={[1]='a',[2]='b'} for i=1,N do t[2]='x' local s=table.concat(t) t[2]='yy' acc(#s) acc(#table.concat(t)) end",
    "the same around insert and remove": "local t={[1]=1,[2]=2,[3]=3} for i=1,N do table.remove(t) table.insert(t,i) t[3]=nil acc(#t) t[3]=1 end",
    "the same around a new key": "for i=1,N do local t={[1]=1,[2]=2,[3]=3} t[3]=nil t[4]=4 t[3]=i t[7]=7 acc(#t) t[6]=6 acc(#t) end",
    "{...}": "local function g(...) local t={...} return #t end for i=1,N do acc(g(1,nil,3)) acc(g()) acc(g(nil)) acc(g(1,2,nil,4,nil)) end",
    "{...} and more keys": "local function g(...) local t={...} t[8]=8 t[5]=5 t[3]=nil t[7]=7 local n=#t for k in pairs(t) do n=n*10+k end return n end for i=1,N do acc(g(1,2,3)) acc(g(1,nil,3)) end",
    "{f()}": "local function f(i) if i%3==0 then return 1,nil,3 elseif i%3==1 then return end return nil,2,3,4,nil end for i=1,N do local t={f(i)} acc(#t) local q={1,nil,f(i)} acc(#q) end",
    "{...} in a table from before": "local t local function g(...) t={...} end for i=1,N do g(1,nil,3) t[4]=4 acc(#t) t[4]=nil acc(#t) end",
    "pack, unpack and select": "local function g(...) local t=table.pack(...) return #t+select('#',table.unpack(t))*10+select('#',table.unpack(t,1,t.n))*100 end for i=1,N do acc(g(1,nil,3)) acc(g(nil,2,3,nil)) end",
}
LOOPS.update({
    "bits of numbers from 2^51 on": "local f,k=(1<<51)|(1<<3),(1<<52)-1 for i=1,N do acc(f&8) acc((f|1)-f) acc((f~5)-f) acc((k+i&1023)==(i-1&1023)) acc((-f-i&15)==(-8-i&15)) end",
    "bits of a sum of halves": "local h=0.5 for i=1,N do local a=(i%9+h)+h acc(a&7) acc(a|8) acc(a~3) acc(a<<60>>60) acc(-a>>60) end",
    "shifts of numbers from 2^51 on": "local t={1<<51,(1<<52)+5,(1<<53)-1,-(1<<51)-3} for i=1,N do local a=t[i%4+1]-i%3 acc(a>>20) acc(a>>50) acc(a<<11) acc(a<<20) acc(a<<62) acc(a<<-30) end",
})
# A new table that code reaches in another way than by its local: a trace may not keep what it knows of it.
LOOPS.update({
    "a field set through a closure": "local function g(i) local q={n=0} local f=function(v) q.n=v end f(i) return q.n end for i=1,N do acc(g(i)==i) end",
    "an item set through a closure": "for i=1,N do local q={0} local f=function(v) q[1]=v end f(i) acc(q[1]==i) end",
    "a new field through a closure": "local function g(i) local q={} local f=function(v) q.n=v end f(i) return q.n end for i=1,N do acc(g(i)==i) end",
    "a field removed through a closure": "local function g() local q={a=1} local f=function() q.a=nil end f() return q.a end for i=1,N do acc(g()) end",
    "a field read in a closure": "local function g(i) local q={n=0} local f=function() return q.n end q.n=i local a=f() q.n=-i return a+q.n end for i=1,N do acc(g(i)) end",
    "a length changed through a closure": "local function g(i) local q={} local f=function(v) q[#q+1]=v end f(i) f(i) return #q end for i=1,N do acc(g(i)) end",
    "a metatable set through a closure": "local mt={__index={z=5}} local function g() local q={} local f=function() setmetatable(q,mt) end f() return q.z end for i=1,N do acc(g()) end",
    "a local set through a closure": "for i=1,N do local t=9 local f=function(x) t=x end f(i) acc(t==i) end",
    "a local set through a closure in a closure": "for i=1,N do local t=9 local f=function(x) local g=function() t=x end g() end f(i) acc(t==i) end",
    "a local set through a closure in a table": "for i=1,N do local t=9 local o={set=function(x) t=x end,get=function() return t end} o.set(i) acc(t==i and o.get()==i) t=5 acc(o.get()) end",
    "a table as a key, next": "local function g(i) local t={n=0} local set={} set[t]=true local k=next(set) k.n=i return t.n end for i=1,N do acc(g(i)==i) end",
    "a table as a key, pairs": "local function g(i) local t={0} local set={} set[t]=true for k in pairs(set) do k[1]=i end return t[1] end for i=1,N do acc(g(i)==i) end",
    "a table as a key and a value": "local function g(i) local t={n=0} local set={} set[t]=t set[t].n=i return t.n end for i=1,N do acc(g(i)==i) end",
})
for name, code in LOOPS.items():
    CASES[name] = ("local c, N = {}, 7000 local function acc(n) n = tostring(n) c[n] = (c[n] or 0) + 1 end " + code
                   + " local o = {} for k, v in pairs(c) do o[#o + 1] = k .. ': ' .. v end table.sort(o) p(table.concat(o, ', '))")
# Lua 5.4 stores the items of a list in groups of 50, but makes room for all of them at once.
for name, items in {"a branch": "nil, i % 3 == 0 and 1 or nil, 1", "no branch": "nil, i, 1", "two groups more": "nil, " * 99 + "i % 3 == 0 and 1 or nil, nil, 1",
                    "an open end": "nil, i, nil, f()", "groups and an open end": "nil, " * 57 + "i, f()"}.items():
    CASES[f"more than 50 items, {name}"] = ("local function f() return nil, 1, nil end for i = 1, 7 do for _, t in ipairs{{" + "1, " * 50 + items + "}, {" + "i, " * 50 + items
                                           + "}} do p(#t) t[90] = 1 t[160] = 1 t[300] = 1 local o = {} for k in pairs(t) do o[#o + 1] = k end p(#t, table.concat(o, ' ')) end end")
for count in (2044, 2045, 2046, 2047, 2048):  # LuaJIT's instruction has 11 bits for the size, and its largest number means another one
    CASES[f"{count} items"] = ("for i = 1, 3 do local t = {" + "i, " * (count - 3) + f"nil, i, nil}} p(#t) for _, k in ipairs{{{count + 40}, {count + 1}}} do t[k] = 1 p(#t) end "
                               "local o = 0 for k in pairs(t) do o = (o * 31 + k) % 65521 end p(o) end")
FIELDS = "local function f(...) return ... end for i = 1, 3 do local t = {%s} local n = #t for k, v in pairs(t) do if type(v) == 'table' then n = n * 10 + #v end end p(n, t.x, t[1] and 1, t[2], t[3], t[0.5]) end"
for name, items in {"a table first": "x = i, {}, 7", "an empty table only": "x = i, {}", "a table and a call": "x = i, {}, f(i, 8)", "a full table first": "x = i, {i, 2}, 7",
                    "a float key": "[0.5] = i, {}, 7", "a field after it": "{}, 7, x = i", "a call as a field": "x = f(i), {}, f(7)", "50 more": "x = i, {}, " + "i, " * 60 + "9",
                    "a table in the second group": "x = i, " + "i, " * 50 + "{}, 9"}.items():
    CASES[f"fields and a list, {name}"] = FIELDS % items
# A local that inner functions share, in a loop: each assignment must reach them, also one by a jump.
for value in ("i % 2 == 0 and i or 7", "x or 7", "x and i", "a and i", "a or i", "i == 2", "i < 3", "not (i < 3)", "not a", "x == 9 or nil", "a and x and i or x", "f(i)", "nil", "{i} and i"):
    CASES[f"a shared local becomes {value}"] = ("local function f(...) return ... end for i = 1, 4 do local a, x = i % 2 == 0, 0 local function get() return x end local function set(v) x = v end "
                                                f"set(i > 2 and 9 or nil) x = {value} p(x, get()) set(8) x = {value} p(get(), x) set(6) p(x) end")
CASES["more than 2046 items"] = "for i = 1, 2 do local t = {" + "i, " * 2060 + "nil, i} p(#t) t[5000] = 1 t[4000] = 1 local o = {} for k in pairs(t) do o[#o + 1] = k end p(#t, o[#o]) end"


@pytest.fixture(scope="module")
def engine():
    try:
        return luajit.runtime_class()
    except luajit.NoBuild as e:
        pytest.skip(f"no LuaJIT build: {e}")


@pytest.mark.parametrize("jit", ["own options", True, False], ids=["own options", "jit", "interpreter"])
@pytest.mark.parametrize("name", CASES)
def test_a_program_prints_the_same_on_both_engines(engine, name, jit):
    from lupa import lua54
    code = HEAD + CASES[name] + " return table.concat(OUT, '\\n')"
    lua = engine()
    if jit == "own options":
        pass
    elif jit:
        lua.engine.jit.opt.start("hotloop=2", "hotexit=2", "maxside=100", "tryside=4")
    else:
        lua.engine.jit.off()
    want, got = lua54.LuaRuntime().execute(code).split("\n"), lua.execute(code).split("\n")
    different = [(w, g) for w, g in zip(want, got) if w != g]
    assert not different and len(want) == len(got), f"{len(different)} of {len(want)} lines differ: {different[:3]}"


# What the docstring of gamelab.luajit says under "What differs": {program: (Lua 5.4's answer, LuaJIT's)}, "error" for an error.
DIFFERENCES = {
    "return 3.0 .. ' ' .. 1e15 .. ' ' .. math.type(1.0)": ("3.0 1e+15 float", "3 1000000000000000 integer"),
    "return (1 << 53) + 1 .. ''": ("9007199254740993", "9007199254740992"),
    "local z = 0 return 1 / (z * -1)": ("inf", "-inf"),
    "return 1 / math.ceil(-0.5)": ("inf", "-inf"),
    "return 5 // 0.0": ("inf", "error"),
    "return 1.5 << 1": ("error", "3"),
    "return ~1.5": ("error", "-2.5"),
    "return '3' & 1": ("error", "1"),
    "return 1e30 & 1": ("error", "0"),
    "return tostring(math.fmod(1, 0)):gsub('-', '') .. ''": ("error", "nan"),
    "return string.format('%d', 2.5)": ("error", "2"),
    "return (select(2, utf8.len('abc', 1, 4)))": ("error", "4"),
    "return setmetatable({}, {__mod = function() return 1 end}) % 1": ("1", "error"),
    "return setmetatable({}, {__band = function() return 1 end}) & 1": ("1", "error"),
    "return setmetatable({}, {__pow = function() return 'pow' end, __mul = function() return 'mul' end}) ^ 2": ("pow", "mul"),
    "local function new() return setmetatable({}, {__eq = function() return true end}) end return new() == new()": ("True", "False"),
    "return setmetatable({}, {__concat = function(_, x) return type(x) end}) .. 5": ("number", "string"),
    "return setmetatable({}, {__call = setmetatable({}, {__call = function() return 1 end})})()": ("1", "error"),
    "return (string.gsub('a b cd', ' *', '-'))": ("-a-b-c-d-", "-a--b--c-d-"),
    "return string.gmatch('abc', '%a', 3)()": ("c", "a"),
    "return (string.find('b$a', '$\\0?'))": ("2", "4"),
    "return tostring(tonumber('inf')) .. tostring(tonumber('0b11'))": ("nilnil", "inf3"),
    "math.randomseed(1) return math.random(1000000) == 757150": ("True", "False"),
    "local x <close> = setmetatable({}, {__close = function() end}) return 1": ("1", "error"),
    "return tostring(coroutine.close or utf8.offset or string.packsize or warn):sub(1, 8)": ("function", "nil"),
    "return #string.pack('i2', 1)": ("2", "error"),
    "return select('#', table.unpack({}, 1, 100000))": ("100000", "error"),
    "return string.format('%q', 0.5)": ("0x1p-1", '"0.5"'),
}


@pytest.mark.parametrize("code", DIFFERENCES)
def test_the_differences_are_those_of_the_docstring(engine, code):
    from lupa import lua54
    answers = tuple(luajit_fuzz.run(lua, code)[0] for lua in (lua54.LuaRuntime(), engine()))
    assert tuple("error" if a.startswith("error") else a for a in answers) == DIFFERENCES[code]


@pytest.mark.parametrize("first", range(1, 201, 25))
def test_random_programs_give_the_same_on_both_engines(engine, first):
    """200 programs; `python -m tests.luajit_fuzz` runs any number."""
    refused = 0
    for seed in range(first, first + 25):
        found, want = luajit_fuzz.differences(engine, seed)
        assert not found, f"seed {seed}: {found}"
        refused += want[0].startswith("error")
    assert refused < 5


STEADY = """import json, sys
from lupa import lua54
print(json.dumps([str(lua54.LuaRuntime().execute(code)).split(chr(10)) for code in json.load(sys.stdin)]))"""


def answers_of_lua54(programs, processes=1500):
    """For each program, line by line, the set of the answers of Lua 5.4; None where it has many (then not all of them were seen). Each time
    in a new process, because the runtimes of one process hash strings with the same seed."""
    text = json.dumps(programs)

    def answers(_):
        return json.loads(subprocess.run([sys.executable, "-c", STEADY], input=text, capture_output=True, text=True, check=True).stdout)
    with ThreadPoolExecutor(8) as pool:
        runs = list(pool.map(answers, range(processes)))
    return [[seen if len(seen := set(lines)) <= 4 else None for lines in zip(*program, strict=True)] for program in zip(*runs, strict=True)]


def in_loop(code):
    """The same program, but compiled: it runs 100 times in a hot loop, and all its answers are given."""
    return f"local seen = {{}} for i = 1, 100 do local n = (function() {code} end)() seen[n] = true end local o = '' for n in pairs(seen) do o = o .. n .. ' ' end return o"


@pytest.fixture(scope="module")
def one_node(engine):
    """{name: [(program, what Lua 5.4 answers)]}: as it stands, and in a loop."""
    programs = [code for plain in ONE_NODE.values() for code in (plain, in_loop(plain))]
    pairs = list(zip(programs, answers_of_lua54(programs), strict=True))
    return {name: pairs[2 * i:2 * i + 2] for i, name in enumerate(ONE_NODE)}


@pytest.fixture(scope="module")
def all_types(engine):
    programs = [HEAD + text + " return table.concat(OUT, '\\n')" for text in [KEYS % (s, s) for s in range(1, 5)] + [constructors(s) for s in range(4)]]
    return list(zip(programs, answers_of_lua54(programs), strict=True))


@pytest.mark.parametrize("jit", [True, False], ids=["jit", "interpreter"])
@pytest.mark.parametrize("name", ONE_NODE)
def test_a_hash_part_of_one_node_is_full_with_one_key(engine, one_node, name, jit):
    for code, want in one_node[name]:
        want, = want
        assert len(want) == 1
        got = []
        for _ in range(16):
            lua = engine()
            lua.engine.jit.opt.start("hotloop=2", "hotexit=2", "maxside=100", "tryside=4") if jit else lua.engine.jit.off()
            got.append(str(lua.execute(code)))
        assert set(got) == want


@pytest.mark.parametrize("jit", [True, False], ids=["jit", "interpreter"])
@pytest.mark.parametrize("program", range(8))
def test_tables_with_keys_of_all_types_answer_as_on_lua_5_4(engine, all_types, program, jit):
    code, want = all_types[program]
    assert sum(w is not None for w in want) > len(want) / 2
    for _ in range(8):
        lua = engine()
        lua.engine.jit.opt.start("hotloop=2", "hotexit=2", "maxside=100", "tryside=4") if jit else lua.engine.jit.off()
        got = lua.execute(code).split("\n")
        different = [(i, w, g) for i, (w, g) in enumerate(zip(want, got, strict=True)) if w is not None and g not in w]
        assert not different, f"{len(different)} of {len(want)} lines differ: {different[:3]}"


@pytest.mark.parametrize("jit", [True, False], ids=["jit", "interpreter"])
@pytest.mark.parametrize("code", ["a % b", "a // b", "a % 0", "a // 0"])
def test_an_integer_by_zero_is_an_error_and_a_float_is_not(engine, code, jit):
    from lupa import lua54
    program = ("local function f(a, b) return %s end local o = {} for _, a in ipairs{7, -7, 0, 7.5, 1/0, 0/0} do for i = 1, 60 do "
               "o[#o + 1] = tostring(select(2, pcall(f, a, 0))):gsub('^.*: ', '') end end return table.concat(o, '\\n')") % code
    lua = engine()
    lua.engine.jit.opt.start("hotloop=2", "hotexit=2") if jit else lua.engine.jit.off()
    assert lua.execute(program).replace("-nan", "nan") == lua54.LuaRuntime().execute(program).replace("-nan", "nan")


def test_the_chunk_of_an_error_and_a_syntax_error_are_told(engine):
    lua = engine()
    assert lua.eval("select(2, load('x = = 1', 'made-up'))").startswith('[string "made-up"]:1:')
    with pytest.raises(luajit._module().LuaError, match="oops"):
        lua.execute("error('oops')")


def test_a_program_does_not_see_luajit(engine):
    assert engine().eval("bit == nil and jit == nil and ffi == nil and loadstring == nil and table.grow == nil and table.bseek == nil "
                         "and not pcall(require, 'ffi') and _VERSION == 'Lua 5.4'")


# the switch ---------------------------------------------------------------------------------------------------------------------

def child(code, work, **env):
    env = {**{k: v for k, v in os.environ.items() if k != luajit.VARIABLE}, "GAMELAB_WORK_DIR": str(work), **env}
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)


def made_up_build(work, packs):
    folder = work / "luajit" / luajit.source_hash()
    folder.mkdir(parents=True)
    (folder / "build.json").write_text(json.dumps({"source": luajit.source_hash(), "helpers": "", "packs": packs}))
    for name in ("luat", "luajit21.so"):
        (folder / name).write_text("made up")


@pytest.fixture
def work(tmp_path):
    (tmp_path / "work" / "igame").mkdir(parents=True)
    (tmp_path / "work" / "igame" / "manifest.json").write_text("made up")
    return tmp_path / "work"


PACK = "48168fa99cb7e014"  # sha256 of "made up"
TELL = "import sys; from gamelab.sim import host; print(host.new_runtime.__name__, 'lupa' in sys.modules)"


@pytest.mark.parametrize("env", [{}, {luajit.VARIABLE: ""}, {luajit.VARIABLE: "lua54"}])
def test_without_the_switch_nothing_changes(work, env):
    p = child(TELL, work, **env)
    assert p.stdout.split() == ["new_runtime", "False"], p.stderr


@pytest.mark.parametrize("prepare, message", [
    (lambda work: None, "there is none at all"),
    (lambda work: (work / "luajit" / "0ld").mkdir(parents=True) or (work / "luajit" / "0ld" / "build.json").write_text("{}"), "stale: 0ld"),
    (lambda work: made_up_build(work, []), f"it is {PACK}; the build knows none"),
    (lambda work: made_up_build(work, ["0ther"]), f"it is {PACK}; the build knows 0ther"),
], ids=["no build", "stale", "no pack", "another pack"])
def test_a_missing_or_stale_build_is_refused(work, prepare, message):
    prepare(work)
    p = child(TELL, work, **{luajit.VARIABLE: "luajit"})
    assert p.returncode and not p.stdout, p.stdout
    assert "NoBuild" in p.stderr and message in p.stderr and luajit.BUILD in p.stderr, p.stderr


def test_an_unknown_engine_is_refused(work):
    p = child("import gamelab", work, **{luajit.VARIABLE: "luajit2"})
    assert p.returncode and "luajit2" in p.stderr


def test_the_status_command_tells_the_same(work):
    p = child("import sys; from tools import luajit_build; sys.exit(luajit_build.main(['--status']))", work)
    assert p.returncode == 1 and "there is none at all" in p.stderr


def test_the_text_that_is_replaced_is_in_the_host():
    from gamelab.sim import host
    replaced = luajit._host_lua(host)
    assert len(replaced) == 4 and all(new != old for old, new in replaced.items())
    changed = SimpleNamespace(**{**vars(host), "HEX_NATIVE": "another text"})
    with pytest.raises(luajit.NoBuild, match="host.py has changed"):
        luajit._host_lua(changed)


@pytest.fixture
def on(monkeypatch):
    """A function that selects LuaJIT for the keys (the variable itself is read once, when gamelab is imported)."""
    monkeypatch.setattr(luajit, "selected", lambda: False)
    return lambda: monkeypatch.setattr(luajit, "selected", lambda: True)


def test_results_say_which_engine_played_them(on):
    from tools import history, opt_bench, stage_pngs
    keys = lambda: (history.engine_digest(), stage_pngs.code_digest(), opt_bench.pack_id())  # noqa: E731
    stock = keys()
    assert luajit.digest() == b"" and luajit.stamp() == {}
    on()
    assert not set(stock) & set(keys())


def test_a_raid_floor_of_the_other_engine_is_not_this_runs(on):
    from tools import raid
    doc = {"inputs": luajit.stamp(), "stages": {}}
    assert "engine" not in raid.saved_differences(doc, luajit.stamp(), {}, 1, set())
    on()
    assert "engine" in raid.saved_differences(doc, luajit.stamp(), {}, 1, set())
    doc = {"inputs": luajit.stamp(), "stages": {}}
    assert "engine" not in raid.saved_differences(doc, luajit.stamp(), {}, 1, set())
    assert "engine" in raid.saved_differences(doc, {}, {}, 1, set())


def test_a_floor_of_the_other_engine_is_another_setup(on, monkeypatch):
    from tools import floor_teams, lineup
    monkeypatch.setattr(lineup, "pack_hash", lambda: "p")
    run = SimpleNamespace(ults="auto", mode=1, template_hash="t", account={"uid": 1})
    args = SimpleNamespace(captures=[], mode="m")
    inputs = lambda: floor_teams.Run.inputs(run, args, 5, False, [1], [2])  # noqa: E731
    stock = inputs()
    assert "engine" not in stock and floor_teams.same_setup(stock, stock)
    on()
    assert not floor_teams.same_setup(stock, inputs()) and floor_teams.same_setup(inputs(), inputs())


def test_the_variable_set_after_the_import_is_refused(work):
    code = ("import os; from gamelab import luajit; os.environ[luajit.VARIABLE] = 'luajit'\n"
            "try: luajit.digest()\nexcept ValueError as e: print(e)")
    assert "after gamelab was imported" in child(code, work).stdout


# a build that is not whole ------------------------------------------------------------------------------------------------------

@pytest.fixture
def own(engine, tmp_path, monkeypatch):
    """The folder of a build that a test may break: the programs of the real one, and an empty cache."""
    for name in ("luat", "luajit21.so", "build.json"):
        (tmp_path / name).symlink_to(luajit.folder() / name)
    (tmp_path / "cache").mkdir()
    monkeypatch.setattr(luajit, "folder", lambda: tmp_path)
    monkeypatch.setattr(luajit, "_failure", None)
    return tmp_path


PROGRAM = "local s = 0 for i = 1, 10 do s = s + i end return s"


@pytest.mark.parametrize("damage", [lambda b: b"", lambda b: b[:len(b) // 2], lambda b: b[:-1] + bytes([b[-1] ^ 1]), lambda b: b[8:]],
                         ids=["empty", "half", "one bit", "no head"])
def test_a_damaged_cache_file_is_made_again(engine, own, damage):
    assert engine().eval("(function() " + PROGRAM + " end)()") == 55
    file, = (own / "cache").iterdir()
    whole = file.read_bytes()
    file.write_bytes(damage(whole))
    assert engine().eval("(function() " + PROGRAM + " end)()") == 55
    assert file.read_bytes() == whole and len(list((own / "cache").iterdir())) == 1


@pytest.mark.parametrize("program", ["/bin/false", "/bin/true", "/nowhere"])
def test_a_translator_that_fails_is_no_lost_battle(engine, own, program):
    (own / "luat").unlink()
    (own / "luat").symlink_to(program)

    def battle():
        engine().execute("pcall(load, 'return 1')")  # the game may catch the error
    with pytest.raises(luajit.NoBuild):
        try:
            luajit.whole(battle)()
        except Exception:  # as tools.lineup does for a battle that fails
            pass


def no_build():
    raise luajit.NoBuild("made up")


def test_no_build_in_a_worker_reaches_the_search():
    with ProcessPoolExecutor(1) as pool, pytest.raises(luajit.NoBuild, match="made up"):
        pool.submit(no_build).result()


@pytest.mark.parametrize("name", ["luajit21.so", "luat"])
def test_a_build_without_one_of_its_files_is_none(work, name):
    made_up_build(work, [PACK])
    (work / "luajit" / luajit.source_hash() / name).unlink()
    p = child("import sys; from tools import luajit_build; sys.exit(luajit_build.main(['--status']))", work)
    assert p.returncode == 1 and name in p.stderr and "Traceback" not in p.stderr
    p = child(TELL, work, **{luajit.VARIABLE: "luajit"})
    assert p.returncode and "NoBuild" in p.stderr and name in p.stderr


def test_a_module_that_cannot_be_loaded_is_no_build(work):
    made_up_build(work, [PACK])
    p = child(TELL, work, **{luajit.VARIABLE: "luajit"})
    assert p.returncode and "NoBuild" in p.stderr and "luajit21.so" in p.stderr


def on_luajit(code):
    """stdout and the last line of stderr of `code` in a process on LuaJIT."""
    p = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, luajit.VARIABLE: "luajit"}, capture_output=True, text=True)
    if "was not made for the pack" in p.stderr or "no decoded pack" in p.stderr:
        pytest.skip("the build has no pack")
    return p.stdout.split(), p.stderr.strip()


BATTLE = """from concurrent.futures import ProcessPoolExecutor
from gamelab.sim import host
from tools import opt_bench
def play(_):
    lua = host.new_runtime()
    host.load(lua)
    out = host.run(lua, host.stage(lua, 102105, [{{"tid": t, "level": 100, "quality": 4}} for t in range(1, 6)], seed=1))
    return out["result"]
with ProcessPoolExecutor(1, initializer={start}, initargs=(None,)) as pool:
    print("played", next(pool.map(play, [1])))"""


def test_a_command_that_the_stock_engine_does_not_confirm_plays_no_battle(engine):
    assert on_luajit(BATTLE.format(start="id")) == ([], luajit.UNCONFIRMED)


def test_the_comparison_of_the_engines_plays(engine):
    out, err = on_luajit(BATTLE.format(start="opt_bench._init"))
    assert out[-2:-1] == ["played"], err


def test_the_tables_of_a_picture_are_read_on_luajit(engine):
    out, err = on_luajit("from gamelab.sim import host; from tools import card_tables\n"
                         "print(card_tables.lua_to_py(host.new_runtime().eval('{a = {1, 2}}')) == {'a': [1, 2]})")
    assert out[-1:] == ["True"], err


def test_only_these_may_play_on_luajit():
    """Each other command that plays battles stores or shows them without the stock engine's word."""
    found = {str(f.relative_to(ROOT)) for d in ("gamelab", "tools", "scripts") for f in (ROOT / d).rglob("*.py")
             if "may_play = True" in f.read_text(encoding="utf-8")}
    assert found == {"tools/lineup.py", "tools/opt_bench.py", "tools/check_sim.py", "scripts/sim_bench.py"}


def test_new_runtime_gives_luajit_to_every_thread(engine):
    code = """from concurrent.futures import ThreadPoolExecutor
from gamelab.sim import host
from gamelab import luajit
with ThreadPoolExecutor(4) as pool:
    print(all(hasattr(lua, "engine") for lua in pool.map(lambda _: host.new_runtime(), range(40))))"""
    env = {**os.environ, luajit.VARIABLE: "luajit"}
    p = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
    if "was not made for the pack" in p.stderr or "no decoded pack" in p.stderr:
        pytest.skip("the build has no pack")
    assert p.stdout.split()[-1:] == ["True"], p.stderr


# the build ----------------------------------------------------------------------------------------------------------------------

def test_the_translator_compiles_without_warnings(tmp_path):
    try:
        luajit_build.cargo()
    except luajit_build.Stop as e:
        pytest.skip(str(e))
    luat = luajit_build.translator(tmp_path, RUSTFLAGS="-D warnings")
    lua54 = __import__("lupa").lua54.LuaRuntime(encoding=None)
    chunk = lua54.eval("function(s) return string.dump(load(s)) end")(b"local t = {1, ...} return t[1] + #t")
    source = subprocess.run([luat], input=chunk, capture_output=True, check=True).stdout.decode()
    assert "r0={1,...}" in source and source.startswith("local ENV,mod,")


def test_a_wrong_source_of_lupa_is_refused(tmp_path):
    (tmp_path / "lupa").mkdir()
    (tmp_path / "lupa" / "version.py").write_text("__version__ = '0.1'\n")
    with pytest.raises(luajit_build.Stop, match=importlib.metadata.version("lupa")):
        luajit_build.module(tmp_path, tmp_path, tmp_path / "out.so")


@pytest.mark.parametrize("given", [True, False], ids=["--lupa", "in the builds folder"])
def test_an_archive_with_another_hash_than_in_the_lock_file_is_refused(tmp_path, monkeypatch, given):
    monkeypatch.setattr(luajit, "builds", lambda: tmp_path)
    file = tmp_path / f"lupa-{importlib.metadata.version('lupa')}.tar.gz"
    file.write_bytes(b"made up")
    with pytest.raises(luajit_build.Stop, match="uv.lock"):
        luajit_build.lupa_source(file if given else None, tmp_path / "out")


def test_the_notices_of_what_the_patches_quote_are_here():
    text = (luajit.HERE / "patches" / "COPYRIGHT").read_text()
    assert "2005-2026 Mike Pall" in text and "1994-2025 Lua.org, PUC-Rio" in text
