"""Synthetic: gamelab.sim.native (SIM-10 step 1). Mach-O images are built by hand with struct; no game data.

Each hand-encoded instruction word is checked by what the emulator does with it. Tests on the real binary skip when it
is missing.
"""
import ctypes
import math
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import unicorn  # noqa: F401
    from gamelab.sim import native
except ImportError:  # pragma: no cover
    native = None

ADD_W0_W0_W1 = 0x0B010000
FMADD_D0_D0_D1_D2 = 0x1F410800
PUSH, POP = 0xA9BF7BFD, 0xA8C17BFD
BR_X16 = 0xD61F0200
BLR_X16 = 0xD63F0200
NOP = 0xD503201F
RET = 0xD65F03C0
B_SELF = 0x14000000
LDR_X0_X0 = 0xF9400000  # ldr x0, [x0]
CPU_ARM64, CPU_X86_64 = 0x0100000C, 0x01000007


def bl(frm, to):
    return 0x94000000 | (((to - frm) >> 2) & 0x3FFFFFF)


def b(frm, to):
    return 0x14000000 | (((to - frm) >> 2) & 0x3FFFFFF)


def ldr_lit_x16(frm, to):
    return 0x58000010 | ((((to - frm) >> 2) & 0x7FFFF) << 5)


def seg(name, vmaddr, vmsize, fileoff, filesize, sections=()):
    out = struct.pack("<II16sQQQQiiII", 0x19, 72 + 80 * len(sections), name.encode(), vmaddr, vmsize, fileoff,
                      filesize, 7, 7, len(sections), 0)
    for sname, addr, size, off, typ, r1, r2 in sections:
        out += struct.pack("<16s16sQQIIIIIIII", sname.encode(), name.encode(), addr, size, off, 2, 0, 0, typ, r1, r2, 0)
    return out


def build_macho(funcs, imports, cputype=CPU_ARM64, extra_code=None, no_got=(), data_vmaddr=0x4000, text_addr=0x1000):
    """A thin Mach-O: __TEXT at 0 (header, __text at 0x1000, __stubs at 0x2000), __DATA at 0x4000 (__got at 0x4000,
    free data from 0x5000), __LINKEDIT at 0x8000 with the symbols. `funcs` is a list of (name, builder) where
    builder(addr, symaddr) gives the words of the function; `imports` the undefined names (each gets a stub that loads
    its got slot, and a got slot; a name in `no_got` has a stub and no slot). `data_vmaddr` and `text_addr` move the
    __DATA segment and the __text section, for the cases that must be rejected."""
    syms = []  # (name, ntype, value)
    code = bytearray()
    addrs = {}
    # functions are laid out first so a builder can see every address
    sizes = []
    for name, build in funcs:
        words = build(0, lambda n: 0, lambda n: 0, lambda n: 0)
        sizes.append(4 * len(words))
    pos = 0x1000
    for (name, _), size in zip(funcs, sizes):
        addrs[name] = pos
        pos += size
    stub = {n: 0x2000 + 12 * i for i, n in enumerate(imports)}
    got = {n: 0x4000 + 8 * i for i, n in enumerate(imports)}
    text = bytearray(0x4000)
    for (name, build), size in zip(funcs, sizes):
        words = build(addrs[name], lambda n: addrs[n], lambda n: stub[n], lambda n: got[n])
        assert 4 * len(words) == size
        text[addrs[name]:addrs[name] + size] = struct.pack(f"<{len(words)}I", *words)
        syms.append((name, 0x0F, addrs[name]))
    for n in imports:  # the stub the linker writes: load the pointer slot, branch to it
        text[stub[n]:stub[n] + 12] = struct.pack("<III", ldr_lit_x16(stub[n], got[n]), BR_X16, NOP)
    data = bytearray(0x4000)
    for n in imports:
        syms.append((n, 0x01, 0))
    strtab = b"\0"
    nl = b""
    for name, ntype, value in syms:
        nl += struct.pack("<IBBHQ", len(strtab), ntype, 1 if ntype == 0x0F else 0, 0, value)
        strtab += name.encode() + b"\0"
    nfun = len(funcs)
    indirect = b"".join(struct.pack("<I", nfun + i) for i in range(len(imports)))  # stubs, then got
    indirect += b"".join(struct.pack("<I", 0x80000000 if n in no_got else nfun + i) for i, n in enumerate(imports))
    linkedit = bytearray(0x1000)
    symoff, stroff, indoff = 0x8000, 0x8000 + len(nl), 0x8000 + len(nl) + len(strtab)
    linkedit[0:len(nl)] = nl
    linkedit[len(nl):len(nl) + len(strtab)] = strtab
    linkedit[len(nl) + len(strtab):len(nl) + len(strtab) + len(indirect)] = indirect
    n = len(imports)
    cmds = [
        seg("__TEXT", 0, 0x4000, 0, 0x4000, [("__text", text_addr, 0x1000, 0x1000, 0, 0, 0),
                                            ("__stubs", 0x2000, 12 * n, 0x2000, 8, 0, 12)]),
        seg("__DATA", data_vmaddr, 0x4000, 0x4000, 0x4000, [("__got", 0x4000, 8 * n, 0x4000, 6, n, 0)]),
        seg("__LINKEDIT", 0x8000, 0x1000, 0x8000, 0x1000),
        struct.pack("<IIIIII", 0x2, 24, symoff, len(syms), stroff, len(strtab)),
        struct.pack("<II18I", 0xB, 80, *([0] * 12), indoff, len(indirect) // 4, *([0] * 4)),
    ]
    body = b"".join(cmds)
    header = struct.pack("<IiiIIIII", 0xFEEDFACF, cputype, 0, 6, len(cmds), len(body), 0, 0)
    text[0:32 + len(body)] = header + body
    return bytes(text) + bytes(data) + bytes(linkedit)


def tail(name):
    return lambda a, s, st, g: [b(a, st(name))]


FUNCS = [
    ("_add", lambda a, s, st, g: [ADD_W0_W0_W1, RET]),
    ("_fma", lambda a, s, st, g: [FMADD_D0_D0_D1_D2, RET]),
    ("_sum8", lambda a, s, st, g: [0x8B000000 | i << 16 for i in range(1, 8)] + [RET]),
    ("_dsum8", lambda a, s, st, g: [0x1E602800 | i << 16 for i in range(1, 8)] + [RET]),
    ("_callmalloc", lambda a, s, st, g: [PUSH, bl(a + 4, st("_malloc")), POP, RET]),
    ("_viagot", lambda a, s, st, g: [ldr_lit_x16(a, g("_malloc")), BR_X16]),
    ("_t_free", tail("_free")),
    ("_t_realloc", tail("_realloc")),
    ("_t_memmove", tail("_memmove")),
    ("_t_memcmp", tail("_memcmp")),
    ("_t_strlen", tail("_strlen")),
    ("_callnosuch", lambda a, s, st, g: [PUSH, bl(a + 4, st("_nosuch")), POP, RET]),
    ("_t_abort", tail("_abort")),
    ("_t_sqrt", tail("_sqrt")),
    ("_t_callback", tail("_callback")),
    ("_load", lambda a, s, st, g: [LDR_X0_X0, RET]),
    ("_store", lambda a, s, st, g: [0xF9000020, RET]),  # str x0, [x1]
    ("_spin", lambda a, s, st, g: [B_SELF]),
    # blr through a data slot at 0x5000 that holds a link address (patched in by the test)
    ("_callslot", lambda a, s, st, g: [PUSH, ldr_lit_x16(a + 4, 0x5000), BLR_X16, POP, RET]),
    ("_callnull", lambda a, s, st, g: [PUSH, mov_x(16, 0), BLR_X16, POP, RET]),
    # bodies that would fault if they ran: the hooks must replace them
    ("__Znwm", lambda a, s, st, g: [LDR_X0_X0, RET]),
    ("__ZdlPv", lambda a, s, st, g: [LDR_X0_X0, RET]),
    ("__ZnwmSt11align_val_t", lambda a, s, st, g: [LDR_X0_X0, RET]),
    ("__ZN5igame4_logEPKcPcNS_3LOG8LogLevelEb", lambda a, s, st, g: [LDR_X0_X0, RET]),
    ("_t_bzero", tail("_bzero")),
    ("_t_exp10", tail("___exp10")),
    ("_t_sincos", tail("___sincos_stret")),
    ("_t_sincosf", tail("___sincosf_stret")),
]
IMPORTS = ["_malloc", "_free", "_realloc", "_memmove", "_memcmp", "_strlen", "_nosuch", "_abort", "_sqrt", "_callback",
           "_bzero", "___exp10", "___sincos_stret", "___sincosf_stret"]


@unittest.skipIf(native is None, "unicorn missing")
class SyntheticImage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = build_macho(FUNCS, IMPORTS)

    def machine(self, **kw):
        return native.Machine(native.Image.parse(self.raw), **kw)

    def test_image_symbols_and_imports(self):
        img = native.Image.parse(self.raw)
        self.assertEqual(img.symbols["_add"], 0x1000)
        self.assertNotIn("_malloc", img.symbols)  # undefined: an import
        self.assertEqual(sorted(n for k, _a, n in img.imports if k == "stub"), sorted(IMPORTS))
        self.assertEqual(sorted(n for k, _a, n in img.imports if k == "ptr"), sorted(IMPORTS))
        self.assertEqual(img.symbol_at(0x1004), "_add+0x4")

    def test_add_and_eight_int_and_eight_double_arguments(self):
        m = self.machine()
        self.assertEqual(m.call("_add", ints=(40, 2))[0] & 0xFFFFFFFF, 42)
        self.assertEqual(m.call("_sum8", ints=tuple(range(1, 9)))[0], 36)
        self.assertEqual(m.call("_dsum8", doubles=tuple(0.5 * i for i in range(8)))[2], 14.0)

    def test_fmadd_is_fused(self):
        a, b_, c = 1 + 2.0 ** -52, 1 - 2.0 ** -52, -1.0
        self.assertEqual(a * b_ + c, 0.0)  # two roundings lose the low bits
        d0 = self.machine().call("_fma", doubles=(a, b_, c))[2]
        self.assertEqual(d0, -(2.0 ** -104))
        self.assertEqual(d0, math.fma(a, b_, c) if hasattr(math, "fma") else d0)

    def test_call_through_stub_and_got(self):
        m = self.machine()
        p = m.call("_callmalloc", ints=(24,))[0]
        self.assertGreater(p, 0)
        q = m.call("_viagot", ints=(24,))[0]
        self.assertNotEqual(p, q)

    def test_libm_import(self):
        self.assertEqual(self.machine().call("_t_sqrt", doubles=(2.25,))[2], 1.5)

    def test_malloc_zero_is_unique_nonnull_and_free_zero_is_noop(self):
        m = self.machine()
        a, b_ = m.malloc(0), m.malloc(0)
        self.assertTrue(a and b_ and a != b_)
        m.call("_t_free", ints=(0,))

    def test_realloc_keeps_bytes_and_memmove_overlaps(self):
        m = self.machine()
        p = m.malloc(8)
        m.write(p, b"abcdefgh")
        q = m.call("_t_realloc", ints=(p, 64))[0]
        self.assertEqual(m.read(q, 8), b"abcdefgh")
        m.call("_t_memmove", ints=(q + 2, q, 6))  # overlapping, forward
        self.assertEqual(m.read(q, 8), b"ababcdef")
        m.call("_t_memmove", ints=(q, q + 2, 6))  # overlapping, backward
        self.assertEqual(m.read(q, 6), b"abcdef")
        self.assertEqual(native.s32(m.call("_t_memcmp", ints=(q, q, 6))[0]), 0)
        m.write(q + 16, b"hi\0")
        self.assertEqual(m.call("_t_strlen", ints=(q + 16,))[0], 2)

    def test_two_machines_agree(self):
        def run():
            m = self.machine()
            return [m.call("_callmalloc", ints=(n,))[0] for n in (0, 8, 100, 8)] + [m.call("_add", ints=(1, 2))[0]]
        self.assertEqual(run(), run())

    def test_unknown_symbol(self):
        with self.assertRaisesRegex(native.NativeError, "unknown symbol _missing"):
            self.machine().call("_missing")

    def test_import_without_implementation_names_import_and_caller(self):
        with self.assertRaisesRegex(native.NativeError, r"import _nosuch has no Python implementation.*_callnosuch\+0x8"):
            self.machine().call("_callnosuch")

    def test_abort_raises(self):
        with self.assertRaisesRegex(native.NativeError, "abort"):
            self.machine().call("_t_abort")

    def test_unmapped_read_and_write_name_pc_and_address(self):
        m = self.machine()
        with self.assertRaisesRegex(native.NativeError, r"unmapped read of 0x10 at _load\+0x0"):
            m.call("_load", ints=(0x10,))
        with self.assertRaisesRegex(native.NativeError, r"unmapped write of 0x20 at _store\+0x0"):
            m.call("_store", ints=(1, 0x20))

    def test_budget_exceeded(self):
        with self.assertRaisesRegex(native.NativeError, "budget of 1000 instructions exceeded in _spin"):
            self.machine(budget=1000).call("_spin")

    def test_call_while_a_call_is_running(self):
        m = self.machine(imports={"_callback": lambda mm: mm.call("_add", ints=(1, 2))})
        with self.assertRaisesRegex(native.NativeError, "call while a call is running"):
            m.call("_t_callback")
        self.assertEqual(m.call("_add", ints=(1, 2))[0] & 0xFFFFFFFF, 3)  # usable again

    def test_free_of_unknown_pointer(self):
        with self.assertRaisesRegex(native.NativeError, "not a live allocation"):
            self.machine().call("_t_free", ints=(0x1234,))


@unittest.skipIf(native is None, "unicorn missing")
class Rejected(unittest.TestCase):
    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get("GAMELAB_NATIVE_BINARY")
            os.environ["GAMELAB_NATIVE_BINARY"] = str(Path(d) / "nope")
            try:
                self.assertFalse(native.available())
            finally:
                if old is None:
                    del os.environ["GAMELAB_NATIVE_BINARY"]
                else:
                    os.environ["GAMELAB_NATIVE_BINARY"] = old
            with self.assertRaisesRegex(native.NativeError, "cannot read"):
                native.Image.load(Path(d) / "nope")

    def test_not_a_macho(self):
        with self.assertRaisesRegex(native.NativeError, "not a 64-bit little-endian Mach-O"):
            native.Image.parse(b"\x7fELF" + bytes(64))

    def test_wrong_cputype(self):
        raw = build_macho(FUNCS, IMPORTS, cputype=CPU_X86_64)
        with self.assertRaisesRegex(native.NativeError, "is not arm64"):
            native.Image.parse(raw)

    def fat(self, *slices):
        head = struct.pack(">II", 0xCAFEBABE, len(slices))
        off = 0x4000
        out, body = b"", b""
        for cpu, raw in slices:
            out += struct.pack(">iiIII", cpu, 0, off + len(body), len(raw), 14)
            body += raw + bytes(-len(raw) % 0x4000)
        return head + out + bytes(off - len(head) - len(out)) + body

    def test_fat_with_arm64_slice_loads_and_runs(self):
        raw = self.fat((CPU_X86_64, b"x" * 100), (CPU_ARM64, build_macho(FUNCS, IMPORTS)))
        m = native.Machine(native.Image.parse(raw))
        self.assertEqual(m.call("_add", ints=(1, 2))[0] & 0xFFFFFFFF, 3)

    def test_fat_without_arm64_slice(self):
        with self.assertRaisesRegex(native.NativeError, "no arm64 slice"):
            native.Image.parse(self.fat((CPU_X86_64, b"x" * 100)))


@unittest.skipIf(native is None, "unicorn missing")
class RealBinary(unittest.TestCase):
    """The iOS UnityFramework, when present: tools.check_native selfcheck holds the full counts."""

    @classmethod
    def setUpClass(cls):
        if not native.available():
            raise unittest.SkipTest("iOS UnityFramework not found")
        cls.m = native.Machine(native.Image.load(native.binary_path()))

    def test_sample_round_v1_on_halves(self):
        for v, want in [(0.5, 1), (0.5 - 5e-9, 1), (0.5 - 2e-8, 0), (-0.5, 0), (2.4, 2), (-1.6, -2)]:
            got = native.s32(self.m.call("__ZN5igame16BattleHexgonUtil15sample_round_v1Ed", doubles=(v,))[0])
            self.assertEqual(got, math.floor(v + 0.5 + 1e-8), v)
            self.assertEqual(got, want, v)


# --- SIM-10 step 2: the Lua C API shim. Natives are hand-assembled against `_lua_*` placeholders (the loader
# overwrites their first word with `ret` and hooks it); each word is checked by what the emulator does with it.
def mov_x(rd, imm, shift=0):
    return 0xD2800000 | (shift // 16) << 21 | imm << 5 | rd


def mov_w(rd, imm):
    return 0x52800000 | imm << 5 | rd


def movn_w(rd, n):  # mov w<rd>, #-(n + 1)
    return 0x12800000 | n << 5 | rd


def adr(rd, frm, to):
    imm = to - frm
    return 0x10000000 | (imm & 3) << 29 | ((imm >> 2) & 0x7FFFF) << 5 | rd


MOV_X19_X0, MOV_X1_X0, MOV_X0_X19 = 0xAA0003F3, 0xAA0003E1, 0xAA1303E0
SXTW_X1_W0 = 0x93407C01
FMOV_D0_X1 = 0x9E670020
LUA_NAMES = ["_lua_gettop", "_lua_settop", "_lua_type", "_lua_tonumberx", "_luaL_checkinteger", "_lua_pushinteger",
             "_lua_pushnumber", "_lua_pushvalue", "_lua_rawseti", "_lua_createtable", "_lua_pushstring",
             "_lua_pushcclosure", "_lua_rawset", "_lua_setglobal", "_lua_getglobal", "_lua_pcallk", "_lua_error",
             "_luaL_setfuncs", "_lua_getfield", "_lua_setfield", "_lua_rawget", "_lua_settable", "_lua_setmetatable",
             "_lua_isinteger", "_lua_newuserdatauv"]


def asm(*ops):
    """ops: ints (words), ("bl", name), ("adr", rd, label), ("adrsym", rd, symbol), ("label", name) (no word) or bytes (data words)."""
    def build(a, s, st, g):
        pos, labels = 0, {}
        for op in ops:
            if isinstance(op, tuple) and op[0] == "label":
                labels[op[1]] = a + 4 * pos
            else:
                pos += -(-(len(op) + 1) // 4) if isinstance(op, bytes) else 1
        out = []
        for op in ops:
            at = a + 4 * len(out)
            if isinstance(op, tuple) and op[0] == "label":
                continue
            if isinstance(op, tuple) and op[0] == "bl":
                out.append(bl(at, s(op[1])))
            elif isinstance(op, tuple) and op[0] == "adr":
                out.append(adr(op[1], at, labels.get(op[2], at)))
            elif isinstance(op, tuple) and op[0] == "adrsym":
                out.append(adr(op[1], at, s(op[2])))
            elif isinstance(op, bytes):  # NUL-terminated, padded to whole words
                data = (op + b"\0").ljust(-(-(len(op) + 1) // 4) * 4, b"\0")
                out.extend(int.from_bytes(data[i:i + 4], "little") for i in range(0, len(data), 4))
            else:
                out.append(op)
        return out
    return build


def lua_funcs():
    L = lambda n: ("bl", n)
    funcs = [(n, lambda a, s, st, g: [RET]) for n in LUA_NAMES]
    funcs += [
        # pushes the integer 7 and the number 2.5, returns 2
        ("_t_two", asm(PUSH, MOV_X19_X0, mov_x(1, 7), L("_lua_pushinteger"), MOV_X0_X19, mov_x(1, 0x4004, 48),
                       FMOV_D0_X1, L("_lua_pushnumber"), mov_w(0, 2), POP, RET)),
        ("_t_checkint", asm(PUSH, MOV_X19_X0, mov_w(1, 1), L("_luaL_checkinteger"), MOV_X1_X0, MOV_X0_X19,
                            L("_lua_pushinteger"), mov_w(0, 1), POP, RET)),
        # x1 = index, x2 = isnum pointer (from extra_ints); pushes the number
        ("_t_tonumberx", asm(PUSH, MOV_X19_X0, L("_lua_tonumberx"), MOV_X0_X19, L("_lua_pushnumber"), mov_w(0, 1),
                             POP, RET)),
        ("_t_settop", asm(PUSH, MOV_X19_X0, L("_lua_settop"), MOV_X0_X19, L("_lua_gettop"), POP, RET)),
        ("_t_pushvalue", asm(PUSH, MOV_X19_X0, L("_lua_pushvalue"), MOV_X0_X19, L("_lua_gettop"), POP, RET)),
        ("_t_type", asm(PUSH, MOV_X19_X0, L("_lua_type"), SXTW_X1_W0, MOV_X0_X19, L("_lua_pushinteger"),
                        mov_w(0, 1), POP, RET)),
        # lua_rawseti(L, 1, 3) of the integer 99
        ("_t_rawseti", asm(PUSH, MOV_X19_X0, mov_x(1, 99), L("_lua_pushinteger"), MOV_X0_X19, mov_w(1, 1),
                           mov_x(2, 3), L("_lua_rawseti"), mov_w(0, 0), POP, RET)),
        # a new table {[1] = 5}, returned
        ("_t_newtable", asm(PUSH, MOV_X19_X0, mov_w(1, 0), mov_w(2, 0), L("_lua_createtable"), MOV_X0_X19,
                            mov_x(1, 5), L("_lua_pushinteger"), MOV_X0_X19, mov_w(1, 1), mov_x(2, 1),
                            L("_lua_rawseti"), mov_w(0, 1), POP, RET)),
        ("_t_unimpl", asm(PUSH, L("_luaL_setfuncs"), POP, RET)),
        # x1 = index; lua_getfield(L, x1, "k") pushes the value; results: the value, then the returned type
        ("_t_getfield", asm(PUSH, MOV_X19_X0, ("adr", 2, "k"), L("_lua_getfield"), SXTW_X1_W0, MOV_X0_X19,
                            L("_lua_pushinteger"), mov_w(0, 2), POP, RET, ("label", "k"), b"k")),
        ("_t_setfield", asm(PUSH, ("adr", 2, "k"), L("_lua_setfield"), mov_w(0, 0), POP, RET, ("label", "k"), b"k")),
        ("_t_rawset", asm(PUSH, L("_lua_rawset"), mov_w(0, 0), POP, RET)),
        ("_t_settable", asm(PUSH, L("_lua_settable"), mov_w(0, 0), POP, RET)),
        # results: the value rawget pushed, then its returned type... rawget returns the type in w0
        ("_t_rawget", asm(PUSH, MOV_X19_X0, L("_lua_rawget"), SXTW_X1_W0, MOV_X0_X19, L("_lua_pushinteger"),
                          mov_w(0, 2), POP, RET)),
        ("_t_setmt", asm(PUSH, MOV_X19_X0, L("_lua_setmetatable"), SXTW_X1_W0, MOV_X0_X19, L("_lua_pushinteger"),
                         mov_w(0, 1), POP, RET)),
        ("_t_isint", asm(PUSH, MOV_X19_X0, L("_lua_isinteger"), SXTW_X1_W0, MOV_X0_X19, L("_lua_pushinteger"),
                         mov_w(0, 1), POP, RET)),
        # a userdata with a table as its metatable, returned
        ("_t_mkud_mt", asm(PUSH, MOV_X19_X0, mov_w(1, 8), mov_w(2, 1), L("_lua_newuserdatauv"), MOV_X0_X19,
                           mov_w(1, 0), mov_w(2, 0), L("_lua_createtable"), MOV_X0_X19, movn_w(1, 1),
                           L("_lua_setmetatable"), mov_w(0, 1), POP, RET)),
        ("_t_error", asm(PUSH, MOV_X19_X0, ("adr", 1, "msg"), L("_lua_pushstring"), MOV_X0_X19, L("_lua_error"),
                         POP, RET, ("label", "msg"), b"boom")),
        # getglobal("f"), pushinteger(4), pcallk(1 arg, 1 result); returns the top value (the result or the message)
        ("_t_pcall", asm(PUSH, MOV_X19_X0, ("adr", 1, "f"), L("_lua_getglobal"), MOV_X0_X19, mov_x(1, 4),
                         L("_lua_pushinteger"), MOV_X0_X19, mov_w(1, 1), mov_w(2, 1), mov_w(3, 0), mov_x(4, 0),
                         mov_x(5, 0), L("_lua_pcallk"), mov_w(0, 1), POP, RET, ("label", "f"), b"f")),
        # like a luaopen_*: {ver = 1, two = <_t_two>} registered as the global "Mod"
        ("_t_open", asm(PUSH, MOV_X19_X0, mov_w(1, 0), mov_w(2, 0), L("_lua_createtable"), MOV_X0_X19,
                        ("adr", 1, "ver"), L("_lua_pushstring"), MOV_X0_X19, mov_x(1, 1), L("_lua_pushinteger"),
                        MOV_X0_X19, movn_w(1, 2), L("_lua_rawset"), MOV_X0_X19, ("adr", 1, "two"),
                        L("_lua_pushstring"), MOV_X0_X19, ("adrsym", 1, "_t_two"), mov_w(2, 0),
                        L("_lua_pushcclosure"), MOV_X0_X19, movn_w(1, 2), L("_lua_rawset"), MOV_X0_X19,
                        ("adr", 1, "mod"), L("_lua_setglobal"), mov_w(0, 0), POP, RET,
                        ("label", "ver"), b"ver", ("label", "two"), b"two", ("label", "mod"), b"Mod")),
    ]
    return funcs


@unittest.skipIf(native is None, "unicorn missing")
class LuaApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from lupa import lua54
        except ImportError:
            raise unittest.SkipTest("lupa missing")
        cls.lua54 = lua54
        cls.raw = build_macho(lua_funcs(), [])

    def machine(self, lua=None):
        return native.Machine(native.Image.parse(self.raw), lua=lua)

    def test_push_two_values_and_return_two(self):
        r = self.machine().lua_call("_t_two")
        self.assertEqual(r, [7, 2.5])
        self.assertIs(type(r[0]), int)
        self.assertIs(type(r[1]), float)

    def test_integer_and_float_are_kept_through_push_and_return(self):
        m = self.machine()
        r = m.lua_call("_t_pushvalue", [1, 1.0, 2.0], extra_ints=(-1,))
        self.assertEqual([type(v) for v in r], [int, float, float, float])
        r = m.lua_call("_t_pushvalue", [1, 1.0], extra_ints=(1,))
        self.assertEqual([(type(v), v) for v in r], [(int, 1), (float, 1.0), (int, 1)])

    def test_negative_and_absolute_indices(self):
        m = self.machine()
        self.assertEqual(m.lua_call("_t_pushvalue", [10, 20, 30], extra_ints=(-3,))[-1], 10)
        self.assertEqual(m.lua_call("_t_pushvalue", [10, 20, 30], extra_ints=(2,))[-1], 20)
        self.assertEqual(m.lua_call("_t_pushvalue", [10, 20, 30], extra_ints=(-1,))[-1], 30)
        with self.assertRaisesRegex(native.NativeError, "stack index 4 is not valid"):
            m.lua_call("_t_pushvalue", [10, 20, 30], extra_ints=(4,))

    def test_settop_negative_and_growing(self):
        m = self.machine()
        neg = lambda n: (-n) & 0xFFFFFFFF  # a C int argument
        self.assertEqual(m.lua_call("_t_settop", [1, 2, 3], extra_ints=(5,)), [1, 2, 3, None, None])
        self.assertEqual(m.lua_call("_t_settop", [1, 2, 3], extra_ints=(neg(2),)), [1, 2])
        self.assertEqual(m.lua_call("_t_settop", [1, 2, 3], extra_ints=(neg(1),)), [1, 2, 3])
        self.assertEqual(m.lua_call("_t_settop", [1, 2, 3], extra_ints=(0,)), [])
        with self.assertRaisesRegex(native.NativeError, "below the bottom"):
            m.lua_call("_t_settop", [1, 2, 3], extra_ints=(neg(5),))

    def test_type_is_minus_one_for_no_value(self):
        m = self.machine()
        got = lambda stack, i: m.lua_call("_t_type", stack, extra_ints=(i & 0xFFFFFFFF,))[-1]
        self.assertEqual([got([None, True, 1, 1.5, "s"], i) for i in (1, 2, 3, 4, 5)], [0, 1, 3, 3, 4])
        self.assertEqual(got([1], 2), -1)
        self.assertEqual(got([], -1), -1)
        self.assertEqual(got([self.lua54.LuaRuntime().table()], 1), 5)

    def test_checkinteger_accepts_an_integral_float_and_rejects_the_rest(self):
        m = self.machine()
        r = m.lua_call("_t_checkint", [2.0])
        self.assertEqual((type(r[0]), r[0]), (int, 2))
        self.assertEqual(m.lua_call("_t_checkint", [-3]), [-3])
        with self.assertRaisesRegex(native.LuaError, r"bad argument #1 to '\?' \(number expected, got number has no "
                                                    r"integer representation\)"):
            m.lua_call("_t_checkint", [2.5])
        with self.assertRaisesRegex(native.LuaError, r"bad argument #1 .*number expected, got nil"):
            m.lua_call("_t_checkint", [None])
        with self.assertRaisesRegex(native.LuaError, r"bad argument #1 .*number expected, got no value"):
            m.lua_call("_t_checkint", [])
        self.assertEqual(m.lua_call("_t_checkint", [7]), [7])  # usable after a Lua error

    def test_tonumberx_of_nil_is_zero_and_clears_isnum(self):
        m = self.machine()
        flag = m.malloc(4)
        m.write(flag, struct.pack("<i", 7))
        self.assertEqual(m.lua_call("_t_tonumberx", [None], extra_ints=(1, flag)), [0.0])
        self.assertEqual(struct.unpack("<i", m.read(flag, 4))[0], 0)
        self.assertEqual(m.lua_call("_t_tonumberx", [3], extra_ints=(1, flag)), [3.0])
        self.assertEqual(struct.unpack("<i", m.read(flag, 4))[0], 1)
        self.assertEqual(m.lua_call("_t_tonumberx", [], extra_ints=(1, 0)), [0.0])  # no value, no isnum pointer

    def test_rawseti_mutates_the_callers_table_and_a_table_result_is_lua_only_after_return(self):
        lua = self.lua54.LuaRuntime()
        m = self.machine(lua)
        t = lua.table()
        m.lua_call("_t_rawseti", [t], extra_ints=())
        self.assertEqual(t[3], 99)
        (made,) = m.lua_call("_t_newtable")
        self.assertIsInstance(made, native.Table)
        self.assertEqual(dict(made), {1: 5})
        converted = m.to_lua(made)
        self.assertEqual(self.lua54.lua_type(converted), "table")
        self.assertEqual(converted[1], 5)

    def test_unimplemented_api_name_raises_with_the_caller_and_setfuncs_is_not_implemented(self):
        with self.assertRaisesRegex(NotImplementedError, r"_luaL_setfuncs \(called from _t_unimpl\+0x8\)"):
            self.machine().lua_call("_t_unimpl")

    def test_lua_error_value_and_pcallk(self):
        m = self.machine()
        with self.assertRaises(native.LuaError) as cm:
            m.lua_call("_t_error")
        self.assertEqual(cm.exception.value, "boom")
        lua = self.lua54.LuaRuntime()
        m = self.machine(lua)
        lua.execute("function f(x) return x * 2 end")
        self.assertEqual(m.lua_call("_t_pcall"), [8])
        lua.execute("function f(x) error('bad', 0) end")
        self.assertEqual(m.lua_call("_t_pcall"), ["bad"])

    def test_open_module_returns_the_table_and_records_the_global(self):
        lua = self.lua54.LuaRuntime()
        m = self.machine(lua)
        mod = m.open_module("_t_open")
        self.assertEqual(sorted(mod), ["two", "ver"])
        self.assertEqual(mod["ver"], 1)
        self.assertIsInstance(mod["two"], native.CFunction)
        self.assertEqual(m.global_names["_t_open"], "Mod")
        self.assertIsNone(lua.globals().Mod)  # never written to the runtime
        self.assertEqual(m.lua_call(mod["two"]), [7, 2.5])

    def test_no_lua_hook_without_lua_symbols_and_api_outside_a_call(self):
        m = native.Machine(native.Image.parse(build_macho(FUNCS, IMPORTS)))
        self.assertEqual(m.call("_add", ints=(1, 2))[0] & 0xFFFFFFFF, 3)
        with self.assertRaisesRegex(native.NativeError, "outside Machine.lua_call"):
            m._push(1)

    def test_modules_finds_one_symbol_per_class_or_names_the_candidates(self):
        names = {"__ZN5igame11Vector3Util20luaopen_vector3_utilEP9lua_State": 0, "__ZN5igame11Vector3Util3fooEv": 4,
                 "__ZN5igame14QuaternionUtil23luaopen_quaternion_utilEP9lua_State": 8}
        img = native.Image()
        img.symbols = dict(names)
        with self.assertRaisesRegex(native.NativeError, "BattleMapData: expected one luaopen symbol"):
            native.modules(img)
        img.symbols = {k: v for k, v in img.symbols.items() if "luaopen" in k}
        for cls, sym in (("BattleMapData", "luaopen_a"), ("BattleAStarPath", "luaopen_b"), ("BattleHexgonUtil", "luaopen_c"),
                         ("SmoothPath", "luaopen_d")):
            img.symbols[f"__ZN5igame{len(cls)}{cls}{len(sym)}{sym}EP9lua_State"] = 1
        self.assertEqual(sorted(native.modules(img)), sorted(native.MODULE_CLASSES))
        img.symbols["__ZN5igame11Vector3Util13luaopen_otherEP9lua_State"] = 2
        with self.assertRaisesRegex(native.NativeError, r"Vector3Util: expected one luaopen symbol.*luaopen_other"):
            native.modules(img)


@unittest.skipIf(native is None, "unicorn missing")
class RealModules(unittest.TestCase):
    """The six game luaopen_* through the shim; tools.check_native modules holds the full counts."""

    @classmethod
    def setUpClass(cls):
        if not native.available():
            raise unittest.SkipTest("iOS UnityFramework not found")
        cls.img = native.Image.load(native.binary_path())
        cls.m = native.Machine(cls.img)

    def test_six_modules_open_and_register_their_global(self):
        for glob, sym in native.modules(self.img).items():
            table = self.m.open_module(sym)
            self.assertEqual(self.m.global_names[sym], glob)
            self.assertTrue(any(isinstance(v, native.CFunction) for v in table.values()), glob)

    def test_vector3_distance_on_a_3_4_5_triangle(self):
        t = self.m.open_module(native.modules(self.img)["Vector3Util"])
        self.assertEqual(self.m.lua_call(t["distanceXYZ"], [0.0, 0.0, 0.0, 3.0, 4.0, 0.0]), [5.0])
        self.assertEqual(t["version"], 1)


REG = native.REGISTRY_INDEX if native else 0
neg = lambda n: (-n) & 0xFFFFFFFF  # a C int argument


@unittest.skipIf(native is None, "unicorn missing")
class LinkAddresses(unittest.TestCase):
    """SIM-10 step 3a: the image at its link addresses, imports through their pointer slots."""

    @classmethod
    def setUpClass(cls):
        raw = bytearray(build_macho(FUNCS, IMPORTS))
        probe = native.Image.parse(bytes(raw))
        struct.pack_into("<Q", raw, 0x5000, probe.symbols["_add"])  # data slot 0x5000 holds a link address
        cls.raw = bytes(raw)

    def machine(self, raw=None):
        return native.Machine(native.Image.parse(raw or self.raw))

    def test_data_slot_with_a_link_address_is_called_with_blr(self):
        self.assertEqual(self.machine().call("_callslot", ints=(40, 2))[0] & 0xFFFFFFFF, 42)

    def test_page_zero_reads_fault_and_a_null_call_names_the_caller(self):
        m = self.machine()
        for addr in (0, 0xFF8):
            with self.assertRaisesRegex(native.NativeError, rf"unmapped read of {addr:#x} at _load\+0x0 called from"):
                m.call("_load", ints=(addr,))
        with self.assertRaisesRegex(native.NativeError, r"unmapped fetch of 0x0 at 0x0 called from _callnull\+0xc"):
            m.call("_callnull")

    def test_stub_with_a_slot_reaches_the_import_and_one_without_is_rejected(self):
        self.assertGreater(self.machine().call("_callmalloc", ints=(8,))[0], 0)
        raw = build_macho(FUNCS, IMPORTS, no_got=("_sqrt",))
        with self.assertRaisesRegex(native.NativeError, "stub for _sqrt .* has no pointer slot"):
            self.machine(raw)

    def test_section_in_page_zero_and_segment_above_the_sentinel_are_rejected(self):
        with self.assertRaisesRegex(native.NativeError, "a section at 0x800, in page 0"):
            self.machine(build_macho(FUNCS, IMPORTS, text_addr=0x800))
        with self.assertRaisesRegex(native.NativeError, "above the call sentinel"):
            self.machine(build_macho(FUNCS, IMPORTS, data_vmaddr=native.SENTINEL))

    def test_allocator_hooks_replace_defined_new_and_delete(self):
        m = self.machine()
        p = m.call("__Znwm", ints=(24,))[0]  # the body would fault on x0 = 24
        self.assertGreaterEqual(p, native.HEAP_BASE)
        m.write(p, b"x" * 24)
        m.call("__ZdlPv", ints=(p,))
        m.call("__ZdlPv", ints=(0,))  # delete nullptr
        with self.assertRaisesRegex(native.NativeError, "not a live allocation"):  # a double free
            m.call("__ZdlPv", ints=(p,))
        with self.assertRaisesRegex(NotImplementedError, "align_val_t"):
            m.call("__ZnwmSt11align_val_t", ints=(8, 16))

    def test_log_hook_counts_and_returns(self):
        m = self.machine()
        self.assertEqual(m.log_calls, 0)
        m.call("__ZN5igame4_logEPKcPcNS_3LOG8LogLevelEb", ints=(0x1234, 0, 0, 0))  # the body would fault
        self.assertEqual(m.log_calls, 1)

    def test_bzero(self):
        m = self.machine()
        p = m.malloc(32)
        m.write(p, b"\xff" * 32)
        m.call("_t_bzero", ints=(p, 0))
        self.assertEqual(m.read(p, 32), b"\xff" * 32)
        m.call("_t_bzero", ints=(p + 8, 16))
        self.assertEqual(m.read(p, 32), b"\xff" * 8 + bytes(16) + b"\xff" * 8)

    @unittest.skipUnless(sys.platform == "darwin", "Apple libm entry points")
    def test_libm_pairs_against_ctypes(self):
        lib = ctypes.CDLL(None)
        e = getattr(lib, "__exp10")
        e.restype, e.argtypes = ctypes.c_double, [ctypes.c_double]
        sc = getattr(lib, "__sincos_stret")
        scf = getattr(lib, "__sincosf_stret")

        class P(ctypes.Structure):
            _fields_ = [("a", ctypes.c_double), ("b", ctypes.c_double)]

        class PF(ctypes.Structure):
            _fields_ = [("a", ctypes.c_float), ("b", ctypes.c_float)]
        sc.restype, sc.argtypes = P, [ctypes.c_double]
        scf.restype, scf.argtypes = PF, [ctypes.c_float]
        m = self.machine()
        for x in (0.0, 0.5, -3.0, 1e6):
            self.assertEqual(m.call("_t_exp10", doubles=(x,))[2], e(x), x)
            r = sc(x)
            _, _, d0 = m.call("_t_sincos", doubles=(x,))
            self.assertEqual((d0, native._bits_d(m.reg("d1"))), (r.a, r.b), x)
            f = ctypes.c_float(x).value
            rf = scf(f)
            m.call("_t_sincosf", doubles=(native._bits_d(native._s_bits(f)),))
            self.assertEqual((native._bits_s(m.reg("d0")), native._bits_s(m.reg("d1"))), (rf.a, rf.b), x)


@unittest.skipIf(native is None, "unicorn missing")
class LuaApi3a(unittest.TestCase):
    """SIM-10 step 3a: registry, lua_settable, lua_setmetatable, lua_isinteger."""

    @classmethod
    def setUpClass(cls):
        try:
            from lupa import lua54  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("lupa missing")
        cls.raw = build_macho(lua_funcs(), [])

    def machine(self):
        return native.Machine(native.Image.parse(self.raw))

    def test_registry_missing_key_is_nil_set_then_get_returns_the_value(self):
        m = self.machine()
        self.assertEqual(m.lua_call("_t_getfield", extra_ints=(neg(-REG),)), [None, 0])  # nil, LUA_TNIL
        m.lua_call("_t_setfield", ["hello"], extra_ints=(REG & 0xFFFFFFFF,))
        self.assertEqual(m.registry.get("k"), "hello")
        self.assertEqual(m.registry_writes, 1)
        self.assertEqual(m.lua_call("_t_getfield", extra_ints=(REG & 0xFFFFFFFF,)), ["hello", 4])
        m.lua_call("_t_rawset", ["a", 5], extra_ints=(REG & 0xFFFFFFFF,))
        self.assertEqual(m.lua_call("_t_rawget", ["a"], extra_ints=(REG & 0xFFFFFFFF,)), [5, 3])

    def test_a_pseudo_index_below_the_registry_is_not_implemented(self):
        with self.assertRaises(NotImplementedError):
            self.machine().lua_call("_t_getfield", extra_ints=((REG - 1) & 0xFFFFFFFF,))

    def test_setmetatable_on_userdata_clears_with_nil_and_rejects_other_targets(self):
        m = self.machine()
        ud, mt = native.Userdata(0x1000), native.Table()
        self.assertEqual(m.lua_call("_t_setmt", [ud, mt], extra_ints=(1,)), [1])
        self.assertIs(ud.metatable, mt)
        self.assertEqual(m.lua_call("_t_setmt", [ud, None], extra_ints=(1,)), [1])
        self.assertIsNone(ud.metatable)
        t = native.Table()
        m.lua_call("_t_setmt", [t, mt], extra_ints=(1,))
        self.assertIs(t.metatable, mt)
        with self.assertRaisesRegex(native.NativeError, "lua_setmetatable on a number"):
            m.lua_call("_t_setmt", [5, mt], extra_ints=(1,))

    def test_a_userdata_with_a_metatable_does_not_pass_through_device(self):
        from lupa import lua54
        lua = lua54.LuaRuntime()
        m = self.machine()
        m.lua = lua
        dev = native.Device(lua, m)
        dev.tables = {"M": {"mk": native.CFunction(m.image.symbols["_t_mkud_mt"])}}
        with self.assertRaisesRegex(NotImplementedError, "with a metatable"):
            dev._run("M", "mk", [])

    def test_settable_key_and_value_order_nil_deletes_and_float_key_normalises(self):
        m = self.machine()
        t = native.Table()
        m.lua_call("_t_settable", [t, "x", 7], extra_ints=(1,))
        self.assertEqual(dict(t), {"x": 7})
        m.lua_call("_t_settable", [t, 2.0, "two"], extra_ints=(1,))
        self.assertEqual(t.keys(), ["x", 2])
        self.assertIs(type(t.keys()[1]), int)
        m.lua_call("_t_settable", [t, "x", None], extra_ints=(1,))
        self.assertEqual(dict(t), {2: "two"})

    def test_isinteger(self):
        m = self.machine()
        got = lambda stack, i=1: m.lua_call("_t_isint", stack, extra_ints=(i,))[0]
        self.assertEqual(got([3]), 1)
        for v in (3.0, "3", True, None):
            self.assertEqual(got([v]), 0, v)
        self.assertEqual(got([3], 2), 0)  # an invalid index

    def test_table_keys_are_type_and_value(self):
        t = native.Table()
        t[True], t[1], t[1.0], t["1"] = "bool", "int", "int again", "str"
        self.assertEqual(sorted(map(repr, t.keys())), sorted(map(repr, [True, 1, "1"])))
        self.assertEqual((t.get(True), t.get(1), t.get("1"), t.get(False), t.get(0)),
                         ("bool", "int again", "str", None, None))
        t[False] = "f"
        t[0] = "zero"
        self.assertEqual((t.get(False), t.get(0), len(t)), ("f", "zero", 5))
        t[True] = None
        self.assertNotIn(True, t)
        self.assertIn(1, t)


@unittest.skipIf(native is None, "unicorn missing")
class DeviceGlue(unittest.TestCase):
    """SIM-10 step 3: the closure glue between the six Lua globals and the machine, with a fake machine."""

    class FakeMachine:
        def __init__(self):
            self.image = native.Image()
            self.image.symbols = {f"__ZN5igame{len(c)}{c}12luaopen_fakeEP9lua_State": 0x10
                                  for c in native.MODULE_CLASSES.values()}
            self.calls = []
            self.impl = {1: lambda a: list(a), 2: lambda a: [7, 2.5], 3: lambda a: [],
                         4: lambda a: (_ for _ in ()).throw(native.LuaError("boom")),
                         5: lambda a: [None, a[0] if a else None, None, "x"]}

        def module_tables(self):
            return {g: self.open_module(None) for g in list(native.MODULE_CLASSES) + self.extra}

        extra = []

        def open_module(self, sym):
            return {"echo": native.CFunction(1), "two": native.CFunction(2), "none": native.CFunction(3),
                    "err": native.CFunction(4), "gaps": native.CFunction(5), "version": 1}

        def lua_call(self, cfunc, args):
            self.calls.append((cfunc.addr, list(args)))
            return self.impl[cfunc.addr](args)

        def to_lua(self, v):
            return v

    def setUp(self):
        try:
            from lupa import lua54
        except ImportError:
            self.skipTest("lupa missing")
        self.lua = lua54.LuaRuntime()
        self.machine = self.FakeMachine()
        self.dev = native.install(self.lua, self.machine)

    def pack(self, expr):
        return self.lua.eval(f"function() return table.pack({expr}) end")()

    def test_globals_functions_and_plain_fields(self):
        for glob in native.MODULE_CLASSES:
            self.assertEqual(self.lua.eval(f"{glob}.version"), 1)
            self.assertEqual(self.lua.eval(f"type({glob}.echo)"), "function")

    def test_multiple_returns(self):
        r = self.pack("BattleMapData.two()")
        self.assertEqual((r.n, r[1], r[2]), (2, 7, 2.5))
        self.assertIs(type(r[1]), int)

    def test_nil_in_the_middle_of_the_arguments(self):
        self.pack("Vector3Util.echo(1, nil, 3)")
        self.assertEqual(self.machine.calls[-1], (1, [1, None, 3]))
        r = self.pack("Vector3Util.gaps(9)")  # results with nil at 1 and 3
        self.assertEqual((r.n, r[1], r[2], r[3], r[4]), (4, None, 9, None, "x"))

    def test_zero_results_and_no_arguments(self):
        self.assertEqual(self.lua.eval("select('#', SmoothPath.none())"), 0)
        self.assertEqual(self.machine.calls[-1], (3, []))
        self.assertEqual(self.lua.eval("select('#', SmoothPath.echo())"), 0)

    def test_userdata_round_trip_is_the_same_object(self):
        ud = native.Userdata(0x1234)
        r = self.lua.eval("function(u) return QuaternionUtil.echo(u) end")(ud)
        self.assertIs(r, ud)
        self.assertIs(self.machine.calls[-1][1][0], ud)

    def test_a_native_lua_error_is_a_lua_error_with_its_value(self):
        from lupa import lua54
        with self.assertRaises(lua54.LuaError) as cm:
            self.lua.eval("function() return BattleAStarPath.err() end")()
        self.assertEqual(str(cm.exception).splitlines()[0], "boom")
        self.assertEqual(self.lua.eval("select(2, pcall(BattleAStarPath.err))"), "boom")

    def test_native_lua_error_reaches_host_run_as_runtime_error(self):
        from gamelab.sim import host
        self.lua.execute("LOGS = {}; ed = {BuildBattleSimulatorDataWithInputData = function() return "
                         "BattleAStarPath.err() end}")
        with self.assertRaisesRegex(RuntimeError, "Lua: boom"):
            host.run(self.lua, {"data": {}, "input": {}})

    def test_names_the_binary_does_not_register_are_recorded_and_read_as_nil(self):
        self.assertIsNone(self.lua.eval("BattleMapData.noSuchThing"))
        self.assertEqual(self.dev.unregistered, [("BattleMapData", "noSuchThing")])
        self.assertEqual(self.lua.eval("BattleMapData.two ~= nil"), True)
        self.assertEqual(len(self.dev.unregistered), 1)

    def test_a_destroy_while_running_is_queued_and_other_calls_are_refused(self):
        dev = self.dev
        dev._busy = True
        r = dev._dispatch("BattleMapData", "destroy", self.lua.eval("table.pack(1)"))
        self.assertEqual(r["n"], 0)
        self.assertEqual(dev._queue, [("BattleMapData", "destroy", [1])])
        with self.assertRaisesRegex(native.NativeError, "called while the emulator runs"):
            dev._dispatch("BattleMapData", "two", self.lua.eval("table.pack()"))


if __name__ == "__main__":
    unittest.main()


# --- SIM-10 step 3c: ELF images, built by hand (no game bytes)
LOAD2_VADDR, LOAD2_OFF = 0x5008, 0x3000  # vaddr != offset, not page aligned
SLOT_A, SLOT_B, SLOT_C = 0x5008, 0x5010, 0x5018  # data slots in load 2; the bss tail starts at 0x5028
SHT_DYNSYM_TEST = 11
MOV_W0_42 = 0x52800540  # mov w0, #42


def build_elf(funcs, relocs=(), undef=(), tags=None, hash_=True, shdr=False, ehdr=None, loads=None, drop=()):
    """A minimal AArch64 ET_DYN: load 1 (vaddr = offset 0) holds the header, text at 0x1000, .dynstr 0x2000, .dynsym
    0x2400, DT_HASH 0x2800, RELA 0x2900, JMPREL 0x2A00, .dynamic 0x2C00; load 2 (vaddr 0x5008, offset 0x3000, filesz
    0x20, memsz 0x100) is data with a bss tail. `funcs` is [(name, words)] placed 0x40 apart from 0x1000; `relocs`
    is [(r_offset, type, symbol name or None, addend, "rela"|"jmprel")]; `tags` extra (tag, value); `drop` removes
    dynamic tags; `ehdr` patches (offset, bytes) into the header."""
    names = [n for n, _ in funcs] + list(undef)
    strtab = b"\0"
    nameoff = {}
    for n in names:
        nameoff[n] = len(strtab)
        strtab += n.encode() + b"\0"
    syms = [bytes(24)]
    index = {}
    for i, (n, _w) in enumerate(funcs):
        index[n] = len(syms)
        syms.append(struct.pack("<IBBHQQ", nameoff[n], 0x12, 0, 1, 0x1000 + 0x40 * i, 8))
    for n in undef:
        index[n] = len(syms)
        syms.append(struct.pack("<IBBHQQ", nameoff[n], 0x12, 0, 0, 0, 0))
    img = bytearray(0x3000 + 0x20)
    for i, (_n, words) in enumerate(funcs):
        img[0x1000 + 0x40 * i:0x1000 + 0x40 * i + 4 * len(words)] = struct.pack(f"<{len(words)}I", *words)
    img[0x2000:0x2000 + len(strtab)] = strtab
    for i, s_ in enumerate(syms):
        img[0x2400 + 24 * i:0x2400 + 24 * i + 24] = s_
    img[0x2800:0x2808] = struct.pack("<II", 1, len(syms))
    rec = {"rela": b"", "jmprel": b""}
    for off, typ, sym, addend, table in relocs:
        rec[table] += struct.pack("<QQq", off, (index[sym] << 32 if sym else 0) | typ, addend)
    img[0x2900:0x2900 + len(rec["rela"])] = rec["rela"]
    img[0x2A00:0x2A00 + len(rec["jmprel"])] = rec["jmprel"]
    dyn = [(5, 0x2000), (6, 0x2400), (7, 0x2900), (8, len(rec["rela"])), (9, 24), (23, 0x2A00),
           (2, len(rec["jmprel"])), (20, 7)]
    if hash_:
        dyn.append((4, 0x2800))
    dyn = [(t, v) for t, v in dyn if t not in drop] + list(tags or []) + [(0, 0)]
    for i, (t, v) in enumerate(dyn):
        img[0x2C00 + 16 * i:0x2C00 + 16 * i + 16] = struct.pack("<qQ", t, v)
    phs = [(1, 7, 0, 0, 0x3000, 0x3000), (1, 6, LOAD2_OFF, LOAD2_VADDR, 0x20, 0x100),
           (2, 6, 0x2C00, 0x2C00, 16 * len(dyn), 16 * len(dyn))]
    if loads is not None:
        phs = loads
    out = bytearray(img)
    shoff = 0
    if shdr:
        shoff = len(out)
        out += bytes(64) + struct.pack("<IIQQQQIIQQ", 0, SHT_DYNSYM_TEST, 0, 0x2400, 0x2400, 24 * len(syms), 0, 0, 8, 24)
    head = bytearray(b"\x7fELF" + bytes([2, 1, 1, 0]) + bytes(8))
    head += struct.pack("<HHIQQQIHHHHHH", 3, 183, 1, 0, 64, shoff, 0, 64, 56, len(phs), 64, 2 if shdr else 0, 0)
    for typ, fl, off, va, fsz, msz in phs:
        head += struct.pack("<IIQQQQQQ", typ, fl, off, va, va, fsz, msz, 0x1000)
    for off, patch in ehdr or ():
        head[off:off + len(patch)] = patch
    out[:len(head)] = head
    return bytes(out)


ELF_FUNCS = [
    ("jump_a", [ldr_lit_x16(0x1000, SLOT_A), BR_X16]),
    ("answer", [MOV_W0_42, RET]),
    ("read_bss", [adr(0, 0x1080, SLOT_C + 0x10), LDR_X0_X0, RET]),
    ("call_slot_b", [PUSH, ldr_lit_x16(0x10C4, SLOT_B), BLR_X16, POP, RET]),
]
ELF_RELOCS = [(SLOT_A, 1027, None, 0x1040, "rela"),  # RELATIVE -> answer
              (SLOT_B, 1026, "malloc", 0, "jmprel")]  # JUMP_SLOT -> undefined: a Python import
ELF_UNDEF = ["malloc"]


@unittest.skipIf(native is None, "unicorn missing")
class ElfImage(unittest.TestCase):
    def elf(self, **kw):
        kw.setdefault("relocs", ELF_RELOCS)
        kw.setdefault("undef", ELF_UNDEF)
        return native.Image.parse_elf(build_elf(ELF_FUNCS, **kw))

    def test_format_symbols_and_page_zero(self):
        img = self.elf()
        self.assertEqual(img.format, "elf")
        self.assertEqual(img.symbols["_answer"], 0x1040)
        self.assertNotIn("_malloc", img.symbols)
        self.assertEqual(img.imports, [("ptr", SLOT_B, "_malloc")])
        self.assertEqual(img.segments[0]["sections"][0]["addr"], 0x1000)
        with self.assertRaises(Exception):  # page 0 is unmapped
            native.Machine(img).read(0x10, 4)

    def test_relative_pointer_and_bss_tail_and_second_load(self):
        m = native.Machine(self.elf())
        self.assertEqual(m.call("_jump_a")[0] & 0xFFFFFFFF, 42)  # RELATIVE-relocated pointer in load 2 (vaddr != offset)
        self.assertEqual(m.call("_read_bss")[0], 0)  # 0x5028 is past filesz: zero
        self.assertEqual(m.read(SLOT_A, 8), struct.pack("<Q", 0x1040))

    def test_jump_slot_defined_and_undefined(self):
        relocs = [(SLOT_A, 1026, "answer", 0, "jmprel"), (SLOT_B, 1026, "malloc", 0, "jmprel")]
        m = native.Machine(native.Image.parse_elf(build_elf(ELF_FUNCS, relocs=relocs, undef=ELF_UNDEF)))
        self.assertEqual(m.call("_jump_a")[0] & 0xFFFFFFFF, 42)  # defined: value written
        self.assertGreater(m.call("_call_slot_b", ints=(16,))[0], 0)  # undefined: reaches the shim's malloc

    def test_abs64_and_glob_dat_with_addend(self):
        relocs = [(SLOT_A, 257, "answer", 0, "rela"), (SLOT_B, 1025, "answer", 8, "rela")]
        m = native.Machine(native.Image.parse_elf(build_elf(ELF_FUNCS, relocs=relocs)))
        self.assertEqual(m.read(SLOT_A, 8), struct.pack("<Q", 0x1040))
        self.assertEqual(m.read(SLOT_B, 8), struct.pack("<Q", 0x1048))

    def test_zero_relocations(self):
        img = native.Image.parse_elf(build_elf(ELF_FUNCS, relocs=()))
        self.assertEqual(img.imports, [])
        self.assertEqual(native.Machine(img).call("_answer")[0] & 0xFFFFFFFF, 42)

    def test_symbol_count_from_hash_and_from_section(self):
        by_hash = native.Image.parse_elf(build_elf(ELF_FUNCS, relocs=()))
        by_section = native.Image.parse_elf(build_elf(ELF_FUNCS, relocs=(), hash_=False, shdr=True))
        self.assertEqual(by_hash.symbols, by_section.symbols)
        self.assertEqual(len(by_hash.symbols), len(ELF_FUNCS))

    def test_tls_page_is_mapped(self):
        m = native.Machine(self.elf())
        tp = m.uc.reg_read(m._c.UC_ARM64_REG_TPIDR_EL0)
        self.assertEqual(tp, native.TLS_PAGE)
        self.assertEqual(m.read(tp + 0x28, 8), bytes(8))


@unittest.skipIf(native is None, "unicorn missing")
class ElfRejected(unittest.TestCase):
    def bad(self, regex, **kw):
        kw.setdefault("relocs", ELF_RELOCS)
        kw.setdefault("undef", ELF_UNDEF)
        with self.assertRaisesRegex(native.NativeError, regex):
            native.Image.parse_elf(build_elf(ELF_FUNCS, **kw))

    def test_header_refusals(self):
        self.bad("not 64-bit", ehdr=[(4, bytes([1]))])
        self.bad("not little-endian", ehdr=[(5, bytes([2]))])
        self.bad("not AArch64", ehdr=[(18, struct.pack("<H", 62))])
        self.bad("not ET_DYN", ehdr=[(16, struct.pack("<H", 2))])
        with self.assertRaisesRegex(native.NativeError, "truncated"):
            native.Image.parse_elf(build_elf(ELF_FUNCS)[:40])

    def test_load_refusals(self):
        self.bad("runs past the file", loads=[(1, 7, 0, 0, 0x9000, 0x9000), (2, 6, 0x2C00, 0x2C00, 16, 16)])
        self.bad("filesz .* > memsz", loads=[(1, 7, 0, 0, 0x3000, 0x2000), (2, 6, 0x2C00, 0x2C00, 16, 16)])

    def test_dynamic_refusals(self):
        self.bad("no PT_DYNAMIC", loads=[(1, 7, 0, 0, 0x3000, 0x3000)])
        self.bad("no DT_SYMTAB", drop=(6,))
        self.bad("no DT_STRTAB", drop=(5,))
        self.bad("no symbol count", hash_=False)

    def test_unsupported_relocation_tables(self):
        self.bad("DT_REL is", tags=[(17, 0x2900)])
        self.bad("DT_RELR is", tags=[(36, 0x2900)])
        self.bad("DT_ANDROID_REL is", tags=[(0x6000000F, 0x2900)])
        self.bad("DT_ANDROID_RELA is", tags=[(0x60000011, 0x2900)])
        self.bad("DT_ANDROID_RELR is", tags=[(0x6FFFE000, 0x2900)])
        self.bad("DT_RELAENT 16", drop=(9,), tags=[(9, 16)])

    def test_relocation_refusals(self):
        self.bad("relocation type 1 ", relocs=[(SLOT_A, 1, None, 0, "rela")])
        self.bad("addend", relocs=[(SLOT_B, 1026, "malloc", 4, "jmprel")])
        self.bad("outside every load", relocs=[(0x9000, 1027, None, 0x1040, "rela")])


@unittest.skipIf(native is None, "unicorn missing")
class ElfLoad(unittest.TestCase):
    def load(self, data, name="x.bin"):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / name
            p.write_bytes(data)
            return native.Image.load(p)

    def zip_of(self, members):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for n, data in members.items():
                z.writestr(n, data)
        return buf.getvalue()

    def test_apk_member_read_in_memory(self):
        img = self.load(self.zip_of({native.APK_MEMBER: build_elf(ELF_FUNCS, relocs=ELF_RELOCS, undef=ELF_UNDEF)}), "a.apk")
        self.assertEqual(img.format, "elf")
        self.assertEqual(img.symbols["_answer"], 0x1040)

    def test_bare_elf_and_macho_dispatch(self):
        self.assertEqual(self.load(build_elf(ELF_FUNCS, relocs=())).format, "elf")
        self.assertEqual(self.load(build_macho(FUNCS, IMPORTS)).format, "macho")

    def test_zip_without_member_and_member_not_elf(self):
        with self.assertRaisesRegex(native.NativeError, "no member lib/arm64-v8a/libigame.so"):
            self.load(self.zip_of({"other": b"x"}), "a.apk")
        with self.assertRaisesRegex(native.NativeError, "member is not an ELF"):
            self.load(self.zip_of({native.APK_MEMBER: b"not elf at all"}), "a.apk")

    def test_binary_path_builds(self):
        clean = {k: v for k, v in os.environ.items() if k not in ("GAMELAB_NATIVE_BINARY", "GAMELAB_NATIVE_APK")}
        with mock.patch.dict(os.environ, dict(clean, GAMELAB_NATIVE_APK="/x/apk"), clear=True):
            self.assertEqual(native.binary_path("android"), Path("/x/apk"))
            self.assertIn("UnityFramework", str(native.binary_path()))  # the android override leaves ios alone
        with mock.patch.dict(os.environ, dict(clean, GAMELAB_NATIVE_BINARY="/x/ios"), clear=True):
            self.assertEqual(native.binary_path("ios"), Path("/x/ios"))
            self.assertTrue(str(native.binary_path("android")).endswith("split_config.arm64_v8a.apk"))
        with mock.patch.dict(os.environ, clean, clear=True):
            self.assertIn("UnityFramework", str(native.binary_path()))
            self.assertTrue(str(native.binary_path("android")).endswith("split_config.arm64_v8a.apk"))
            with self.assertRaises(native.NativeError):
                native.binary_path("windows")


class StringToNumber(unittest.TestCase):
    """Machine._number on strings follows Lua's string-to-number rules (lua_stringtonumber)."""
    def test_accepts(self):
        n = native.Machine._number
        for text, want in [("10", 10), (" 10 ", 10), ("-3", -3), ("0x10", 16), ("0XfF", 255), ("-0x10", -16),
                           ("0xffffffffffffffff", -1), ("1.5", 1.5), (".5", 0.5), ("5.", 5.0), ("1e2", 100.0),
                           ("9223372036854775808", 9223372036854775808.0)]:
            got = n(text)
            self.assertEqual((type(got), got), (type(want), want), text)

    def test_rejects(self):
        n = native.Machine._number
        for text in ["nan", "inf", "-inf", "Infinity", "1_0", "", " ", "0x", "1 2", "0x1p4", "abc", "1e", "--1"]:
            self.assertIsNone(n(text), text)


@unittest.skipIf(native is None or not native.binary_path("android").is_file(), "android library missing")
class RealElf(unittest.TestCase):
    def test_properties(self):
        # the load itself raises on any relocation type it does not support, so a load that returns has none left
        img = native.Image.load(native.binary_path("android"))
        self.assertEqual(img.format, "elf")
        self.assertIn("_igame_module_register", img.symbols)
        self.assertTrue(img.imports)
        self.assertEqual(len(img.sha256), 64)


# --- SIM-10 step 3d: imports of the Android library, module registration, teardown
def elf_with(spec, slots=(), imports=()):
    """An ELF whose functions are `spec` [(name, asm builder)] (words resolved at their place, symbols by name) and whose
    JUMP_SLOTs at 0x5030 + 8 k name `imports[k]`; `slots` unused."""
    addr = {n: 0x1000 + 0x40 * i for i, (n, _b) in enumerate(spec)}
    s = lambda n: addr[n]
    funcs = [(n, build(addr[n], s, None, None)) for n, build in spec]
    relocs = [(0x5030 + 8 * k, 1026, n, 0, "jmprel") for k, n in enumerate(imports)]
    return native.Image.parse_elf(build_elf(funcs, relocs=relocs, undef=list(imports)))


def import_callers(imports):
    """[(call_<name>, builder)]: PUSH; ldr x16, slot; blr x16; POP; RET, for each import in order."""
    return [(f"call_{n}", (lambda k: lambda a, s, st, g: [PUSH, ldr_lit_x16(a + 4, 0x5030 + 8 * k), BLR_X16, POP, RET])(k))
            for k, n in enumerate(imports)]


ANDROID_IMPORTS = ["sincos", "sincosf", "__memcpy_chk", "__memmove_chk", "__memset_chk", "__strlen_chk",
                   "__android_log_print", "__android_log_write", "not_implemented_anywhere"]


@unittest.skipIf(native is None, "unicorn missing")
class AndroidImports(unittest.TestCase):
    def machine(self):
        return native.Machine(elf_with(import_callers(ANDROID_IMPORTS), imports=ANDROID_IMPORTS))

    @unittest.skipUnless(sys.platform == "darwin", "Apple libm entry points")
    def test_sincos_writes_8_bytes_each_and_sincosf_4(self):
        lib = ctypes.CDLL(None)

        class P(ctypes.Structure):
            _fields_ = [("a", ctypes.c_double), ("b", ctypes.c_double)]

        class PF(ctypes.Structure):
            _fields_ = [("a", ctypes.c_float), ("b", ctypes.c_float)]
        sc, scf = getattr(lib, "__sincos_stret"), getattr(lib, "__sincosf_stret")
        sc.restype, sc.argtypes = P, [ctypes.c_double]
        scf.restype, scf.argtypes = PF, [ctypes.c_float]
        m = self.machine()
        p = m.malloc(64)
        for x in (0.0, 0.5, -3.0, 1e6):
            m.write(p, b"\xee" * 64)
            m.call("_call_sincos", ints=(p, p + 16), doubles=(x,))
            r = sc(x)
            self.assertEqual(m.read(p, 8), struct.pack("<d", r.a))
            self.assertEqual(m.read(p + 16, 8), struct.pack("<d", r.b))
            self.assertEqual(m.read(p + 8, 8), b"\xee" * 8)  # nothing past the 8 bytes
            self.assertEqual(m.read(p + 24, 8), b"\xee" * 8)
            f = ctypes.c_float(x).value
            m.write(p, b"\xee" * 64)
            m.call("_call_sincosf", ints=(p, p + 16), doubles=(native._bits_d(native._s_bits(f)),))
            rf = scf(f)
            self.assertEqual(m.read(p, 4), struct.pack("<f", rf.a))
            self.assertEqual(m.read(p + 16, 4), struct.pack("<f", rf.b))
            self.assertEqual(m.read(p + 4, 4), b"\xee" * 4)
            self.assertEqual(m.read(p + 20, 4), b"\xee" * 4)

    def test_chk_variants_with_n_zero_and_n_positive(self):
        m = self.machine()
        p = m.malloc(32)
        m.write(p, b"abcdefgh\0" + bytes(23))
        for name in ("memcpy_chk", "memmove_chk"):
            m.write(p + 16, b"\xff" * 8)
            self.assertEqual(m.call(f"_call_{'__' + name}", ints=(p + 16, p, 0, 0))[0], p + 16)  # n = 0: untouched
            self.assertEqual(m.read(p + 16, 8), b"\xff" * 8)
            self.assertEqual(m.call(f"_call_{'__' + name}", ints=(p + 16, p, 4, 4))[0], p + 16)
            self.assertEqual(m.read(p + 16, 8), b"abcd" + b"\xff" * 4)
        m.write(p + 16, b"\xff" * 8)
        self.assertEqual(m.call("_call___memset_chk", ints=(p + 16, 0x41, 0, 0))[0], p + 16)
        self.assertEqual(m.read(p + 16, 8), b"\xff" * 8)
        m.call("_call___memset_chk", ints=(p + 16, 0x41, 3, 3))
        self.assertEqual(m.read(p + 16, 8), b"AAA" + b"\xff" * 5)
        self.assertEqual(m.call("_call___strlen_chk", ints=(p, 0))[0], 8)
        self.assertEqual(m.call("_call___strlen_chk", ints=(p + 8, 1))[0], 0)

    def test_log_calls_are_counted_and_return_zero(self):
        m = self.machine()
        self.assertEqual(m.call("_call___android_log_print", ints=(4, 0, 0))[0], 0)
        self.assertEqual(m.call("_call___android_log_write", ints=(4, 0, 0))[0], 0)
        self.assertEqual(m.log_calls, 2)

    def test_an_import_without_an_implementation_names_itself(self):
        with self.assertRaisesRegex(native.NativeError, "import _not_implemented_anywhere has no Python implementation"):
            self.machine().call("_call_not_implemented_anywhere")


def register_spec(none=False):
    """An ELF with igame_module_register (x0 = L): sets the tables ModA {ver = 1} and ModB {}, and the number Num = 5; it
    returns 99 in x0, which is not a result count. `none`: it sets nothing."""
    L = lambda n: ("bl", n)
    stubs = [(n, lambda a, s, st, g: [RET]) for n in LUA_NAMES]
    stubs = [(n[1:], b) for n, b in stubs]
    table = lambda name: [MOV_X0_X19, mov_w(1, 0), mov_w(2, 0), L("lua_createtable"), MOV_X0_X19,
                          ("adr", 1, name), L("lua_setglobal")]
    body = [PUSH, MOV_X19_X0,
            # ModA = {ver = 1}
            MOV_X0_X19, mov_w(1, 0), mov_w(2, 0), L("lua_createtable"),
            MOV_X0_X19, ("adr", 1, "ver"), L("lua_pushstring"), MOV_X0_X19, mov_x(1, 1), L("lua_pushinteger"),
            MOV_X0_X19, movn_w(1, 2), L("lua_rawset"), MOV_X0_X19, ("adr", 1, "ModA"), L("lua_setglobal"),
            # ModB = {}
            MOV_X0_X19, mov_w(1, 0), mov_w(2, 0), L("lua_createtable"), MOV_X0_X19, ("adr", 1, "ModB"),
            L("lua_setglobal"),
            # Num = 5
            MOV_X0_X19, mov_x(1, 5), L("lua_pushinteger"), MOV_X0_X19, ("adr", 1, "Num"), L("lua_setglobal"),
            mov_x(0, 99), POP, RET,
            ("label", "ver"), b"ver", ("label", "ModA"), b"ModA", ("label", "ModB"), b"ModB", ("label", "Num"), b"Num"]
    if none:
        body = [mov_x(0, 99), RET]
    return stubs + [("igame_module_register", asm(*body))]


@unittest.skipIf(native is None, "unicorn missing")
class ModuleTables(unittest.TestCase):
    def machine(self, spec):
        return native.Machine(elf_with(spec))

    def test_elf_registration_returns_every_table_and_ignores_numbers_and_the_return_value(self):
        m = self.machine(register_spec())
        tables = m.module_tables()
        self.assertEqual(sorted(tables), ["ModA", "ModB"])
        self.assertEqual(tables["ModA"], {"ver": 1})
        self.assertEqual(tables["ModB"], {})
        self.assertEqual(m._frames, [])

    def test_registering_nothing_raises(self):
        with self.assertRaisesRegex(native.NativeError, "set no table globals"):
            self.machine(register_spec(none=True)).module_tables()

    def test_a_missing_symbol_raises(self):
        with self.assertRaisesRegex(native.NativeError, "does not export igame_module_register"):
            native.Machine(native.Image.parse_elf(build_elf(ELF_FUNCS, relocs=(), undef=()))).module_tables()

    def test_macho_uses_the_per_class_openers(self):
        m = native.Machine(native.Image.parse(build_macho(lua_funcs(), [])))
        with self.assertRaisesRegex(native.NativeError, "expected one luaopen symbol"):
            m.module_tables()  # the synthetic Mach-O has none: the Mach-O path is modules(image)


@unittest.skipIf(native is None, "unicorn missing")
class DeviceTeardown(DeviceGlue):
    class SevenMachine(DeviceGlue.FakeMachine):
        extra = ["Extra"]

    def setUp(self):
        try:
            from lupa import lua54
        except ImportError:
            self.skipTest("lupa missing")
        self.lua = lua54.LuaRuntime()
        self.machine = self.SevenMachine()
        self.dev = native.install(self.lua, self.machine)

    def test_every_installed_global_lists_a_field_it_lacks(self):
        self.assertEqual(sorted(self.dev.tables), sorted(list(native.MODULE_CLASSES) + ["Extra"]))
        self.assertEqual(self.dev.registered, 7)
        for g in self.dev.tables:
            self.assertIsNone(self.lua.eval(f"{g}.noSuchThing"))
        self.assertEqual(self.dev.unregistered, [(g, "noSuchThing") for g in self.dev.tables])

    def test_a_finaliser_after_close_never_reaches_the_machine(self):
        calls = len(self.machine.calls)
        self.lua.execute("local t = setmetatable({}, {__gc = function() BattleMapData.echo(1) end}); t = nil; collectgarbage()")
        self.assertGreater(len(self.machine.calls), calls)  # open: a finaliser reaches it
        self.dev.close()
        self.assertIsNone(self.machine.lua)
        calls = len(self.machine.calls)
        self.lua.execute("local t = setmetatable({}, {__gc = function() BattleMapData.echo(1) end}); t = nil; collectgarbage()")
        self.assertEqual(len(self.machine.calls), calls)

    def test_device_refuses_a_macho(self):
        from lupa import lua54
        lua = lua54.LuaRuntime()
        m = native.Machine(native.Image.parse(build_macho(FUNCS, IMPORTS)))
        with mock.patch.object(native.sys, "platform", "darwin"), \
                self.assertRaisesRegex(native.NativeError, "is modified .*docs/design.md"):
            native.load_device(lua, m)


# --- SIM-10 step 4: the per-call compare wrapper, with toy functions in a bare Lua runtime
class CompareWrapper(unittest.TestCase):
    def setUp(self):
        try:
            from lupa import lua54
        except ImportError:
            self.skipTest("lupa missing")
        self.lua = lua54.LuaRuntime()
        self.lua.execute("DRAWS = 0; ed = {rand = function() DRAWS = DRAWS + 1; return DRAWS * 0.25 end}")
        self.lua.execute(native.COMPARE_CORE)
        self.lua.execute("CMP.label = 'b1'")

    def wrap(self, dev, host, key="hex.f", from_arg=1):
        """The wrapper for Lua source `dev` and `host` (function expressions); host may be 'nil' (no host side)."""
        return self.lua.eval(f"CMP.pair('{key}', {dev}, function() return {host} end, {from_arg})")

    def stat(self, key="hex.f"):
        s = self.lua.eval(f"CMP.st['{key}']")
        return {k: s[k] for k in native.COMPARE_FIELDS}

    def test_equal_calls_pass_the_device_values_through(self):
        f = self.wrap("function(a, b) return a + b, a * b end", "function(a, b) return a + b, a * b end")
        self.assertEqual(f(3, 4), (7, 12))
        s = self.stat()
        self.assertEqual((s["calls"], s["equal"]), (1, 1))

    def test_value_mismatch_returns_the_device_value_and_samples_it(self):
        f = self.wrap("function(a) return a + 1 end", "function(a) return a + 2 end")
        self.assertEqual(f(5), 6)
        self.assertEqual((self.stat()["value"], self.stat()["equal"]), (1, 0))
        sample = self.lua.eval("CMP.samples['hex.f'][1]")
        self.assertEqual((sample["label"], sample["class"], sample["args"], sample["dev"], sample["host"]),
                         ("b1", "value", "5", "6", "7"))
        self.assertEqual(self.lua.eval("CMP.bat.b1['hex.f']"), 1)

    def test_each_class(self):
        cases = {
            "type": ("function() return 3 end", "function() return 3.0 end"),
            "nilfalse": ("function() return nil end", "function() return false end"),
            "zero": ("function() return -0.0 end", "function() return 0.0 end"),
            "value": ("function() return 1, 2 end", "function() return 1, 3 end"),
            "error": ("function() return 1 end", "function() error('boom') end"),
        }
        for cls, (dev, host) in cases.items():
            with self.subTest(cls):
                self.lua.execute("CMP.st = {}")
                f = self.wrap(dev, host)
                f()
                s = self.stat()
                self.assertEqual((s[cls], s["calls"], s["equal"]), (1, 1, 0))
                self.assertEqual(sum(s[c] for c in ("value", "type", "nilfalse", "zero", "draws", "error")), 1)

    def test_a_nested_table_is_compared_by_content_and_a_missing_key_is_a_value_difference(self):
        f = self.wrap("function() return {1, {x = 2}} end", "function() return {1, {x = 2}} end")
        f()
        self.assertEqual(self.stat()["equal"], 1)
        g = self.wrap("function() return {1, {x = 2}} end", "function() return {1, {x = 2, y = 3}} end", "hex.g")
        g()
        self.assertEqual(self.stat("hex.g")["value"], 1)

    def test_the_host_side_raising_while_the_device_does_not_is_class_error(self):
        f = self.wrap("function() return 1 end", "function() error('x') end")
        self.assertEqual(f(), 1)
        self.assertEqual(self.stat()["error"], 1)

    def test_both_sides_raising_is_equal_and_the_error_reaches_the_caller(self):
        from lupa import lua54
        f = self.wrap("function() error('dev') end", "function() error('host') end")
        with self.assertRaisesRegex(lua54.LuaError, "dev"):
            f()
        s = self.stat()
        self.assertEqual((s["equal"], s["error"]), (1, 0))
        self.assertEqual(self.lua.eval("CMP.phase"), None)

    def test_the_device_raising_while_the_host_does_not_is_class_error_and_raises(self):
        from lupa import lua54
        f = self.wrap("function() error('dev') end", "function() return 1 end")
        with self.assertRaises(lua54.LuaError):
            f()
        self.assertEqual(self.stat()["error"], 1)

    def test_one_draw_on_each_side_leaves_the_battles_draw_count_unchanged(self):
        f = self.wrap("function() return ed.rand() end", "function() return ed.rand() end")
        self.assertEqual(f(), 0.25)
        self.assertEqual(self.lua.eval("DRAWS"), 1)  # the host's side replayed the device's draw
        self.assertEqual(self.stat()["equal"], 1)
        self.assertEqual(self.lua.eval("ed.rand()"), 0.5)  # ed.rand is the real one again
        self.assertEqual(self.lua.eval("DRAWS"), 2)

    def test_a_host_side_that_draws_twice_is_class_draws(self):
        f = self.wrap("function() return ed.rand() end", "function() ed.rand(); return ed.rand() end")
        f()
        s = self.stat()
        self.assertEqual((s["draws"], s["equal"]), (1, 0))
        self.assertEqual(self.lua.eval("DRAWS"), 1)

    def test_a_host_side_that_draws_less_is_class_draws(self):
        f = self.wrap("function() return ed.rand() end", "function() return 0.25 end")
        f()
        self.assertEqual(self.stat()["draws"], 1)

    def test_output_tables_appended_in_place_are_compared_after(self):
        dev = "function(x, out) out[#out + 1] = x; return out end"
        f = self.wrap(dev, "function(x, out) out[#out + 1] = x; return out end")
        out = self.lua.eval("{}")
        r = f(7, out)
        self.assertEqual(r[1], 7)
        self.assertEqual(out[1], 7)  # the device wrote into the caller's table; the host wrote into a copy
        self.assertEqual(self.stat()["equal"], 1)
        g = self.wrap(dev, "function(x, out) out[#out + 1] = x + 1; return {} end", "hex.g")
        self.assertEqual(g(7, self.lua.eval("{}"))[1], 7)
        self.assertEqual(self.stat("hex.g")["value"], 1)

    def test_self_is_not_copied_for_map_functions(self):
        f = self.wrap("function(self) self.n = (self.n or 0) + 1 end", "function(self) end", "map.f", 2)
        obj = self.lua.eval("{}")
        f(obj)
        self.assertEqual(obj["n"], 1)
        self.assertEqual(self.stat("map.f")["equal"], 1)

    def test_no_host_side_yet_is_early_and_still_runs_the_device(self):
        f = self.wrap("function() return 4 end", "nil")
        self.assertEqual(f(), 4)
        s = self.stat()
        self.assertEqual((s["early"], s["calls"]), (1, 0))

    def test_calls_made_while_a_pair_runs_go_straight_to_that_side_and_are_not_counted(self):
        self.lua.execute("""
          local hi = function() return 'host' end
          local ho = function() return inner() end
          inner = CMP.pair('hex.inner', function() return 'dev' end, function() return hi end)
          outer = CMP.pair('hex.outer', function() return inner() end, function() return ho end)
        """)
        self.assertEqual(self.lua.eval("outer()"), "dev")
        self.assertEqual(self.lua.eval("CMP.st['hex.inner'].calls"), 0)
        self.assertEqual(self.stat("hex.outer")["value"], 1)  # the device's inner is 'dev', the host's is 'host'
        self.assertEqual(self.stat("hex.outer")["calls"], 1)

    def test_inject_wrapper_compares_hex_and_map_and_counts_the_rest(self):
        self.lua.execute("""
          Vector3 = {}
          ed.BattleHexgonUtil = {Add = function(a, b) return a + b end, OddRToBattlePosition = function(a) return a end}
          local cls = {Go = function(self, x) return x end, GetCachePath = function() return 1 end}
          ed.BattleMapMgr = {class = cls}
          Other = {Z = function() return 1 end}
          _INJECT_CPP_FUNC_MAP = {}
          InjectCppMathFunc = function(tb, name, new, skip) if new then tb[name] = new end end
          CMP.install_inject()
          InjectCppMathFunc(ed.BattleHexgonUtil, 'Add', function(a, b) return a + b + 1 end)
          InjectCppMathFunc(ed.BattleHexgonUtil, 'OddRToBattlePosition', function(a) return a end)
          InjectCppMathFunc(cls, 'Go', function(self, x) return x end)
          InjectCppMathFunc(cls, 'GetCachePath', function() return 2 end, true)
          InjectCppMathFunc(Other, 'Z', function() return 2 end)
          InjectCppMathFunc(Vector3, 'V', function() return 3 end)
        """)
        self.assertEqual(self.lua.eval("ed.BattleHexgonUtil.Add(1, 2)"), 4)  # the device's value
        self.assertEqual(self.stat("hex.Add")["value"], 1)
        self.assertEqual(self.lua.eval("ed.BattleMapMgr.class.Go({}, 5)"), 5)
        self.assertEqual(self.stat("map.Go")["equal"], 1)
        self.assertEqual(self.lua.eval("ed.BattleMapMgr.class.GetCachePath()"), 2)  # installed, not compared
        self.assertNotIn("map.GetCachePath", [k for k in self.lua.eval("CMP.st").keys()])
        self.assertEqual(self.lua.eval("Other.Z()"), 2)
        self.assertEqual(self.lua.eval("CMP.counts['other.Z']"), 1)
        self.assertEqual(self.lua.eval("Vector3.V()"), 3)  # Vector3 injections pass through
        # the host.HEX_NATIVE names have no host side until hex_ready: early, then compared
        self.assertEqual(self.lua.eval("ed.BattleHexgonUtil.OddRToBattlePosition(9)"), 9)
        self.assertEqual(self.stat("hex.OddRToBattlePosition")["early"], 1)
        self.lua.eval("CMP.hex_ready")("local H = ed.BattleHexgonUtil; H.OddRToBattlePosition = function(a) return a + 1 end; H.CalcDistByCoordinateOddR = function() return 7 end")
        self.assertEqual(self.lua.eval("CMP.hexhost.CalcDistByCoordinateOddR()"), 7)  # step 7b: every name the source set
        self.assertEqual(self.lua.eval("ed.BattleHexgonUtil.OddRToBattlePosition(9)"), 9)
        self.assertEqual(self.stat("hex.OddRToBattlePosition")["value"], 1)
        self.assertEqual(self.lua.eval("rawget(ed.BattleHexgonUtil, 'Add') ~= nil"), True)  # the live table is restored

    def test_map_ready_gives_the_host_side_the_stand_in_and_the_game_the_device_value(self):
        self.lua.execute("""
          Vector3 = {}
          ed.BattleHexgonUtil = {}
          local cls = {Go = function(self, x) return x end, Keep = function(self, x) return x end}
          ed.BattleMapMgr = {class = cls}
          _INJECT_CPP_FUNC_MAP = {}
          InjectCppMathFunc = function(tb, name, new, skip) if new then tb[name] = new end end
          CMP.install_inject()
          InjectCppMathFunc(cls, 'Go', function(self, x) return x end)
          InjectCppMathFunc(cls, 'Keep', function(self, x) return x end)
        """)
        self.lua.eval("CMP.map_ready")(self.lua.execute("return function(M) M.Go = function(self, x) return x + 1 end end"))
        self.assertEqual(self.lua.eval("ed.BattleMapMgr.class.Go({}, 5)"), 5)  # the device's value
        self.assertEqual(self.stat("map.Go")["value"], 1)  # the host answered 6
        self.assertEqual(self.lua.eval("ed.BattleMapMgr.class.Keep({}, 5)"), 5)  # no stand-in: the Lua original
        self.assertEqual(self.stat("map.Keep")["equal"], 1)
        self.assertEqual(self.lua.eval("CMP.maphost.Go ~= nil and CMP.maphost.Keep == nil"), True)

    def test_samples_are_capped_and_hold_numbers_only(self):
        f = self.wrap("function(s) return 1 end", "function(s) return 2 end")
        for _ in range(250):
            f("secret text")
        self.assertEqual(self.stat()["value"], 250)
        self.assertEqual(len(self.lua.eval("CMP.samples['hex.f']")), 200)
        self.assertEqual(self.lua.eval("CMP.samples['hex.f'][1].args"), "str")

    def test_vector3_wrapper_compares_the_six_and_passes_version_and_angle_through(self):
        self.lua.execute("""
          NATIVE_V3 = {version = 1, angle = function() return 'ang' end}
          HOST_V3 = {}
          for _, n in ipairs{'distanceXYZ', 'sqrDistanceXYZ', 'dotXYZ', 'sqrMagnitude', 'crossY', 'cross'} do
            NATIVE_V3[n] = function(a) return a end
            HOST_V3[n] = function(a) return a end
          end
          HOST_V3.crossY = function(a) return a + 1 end
          CMP.install_v3()
        """)
        self.assertEqual(self.lua.eval("Vector3Util.version"), 1)
        self.assertEqual(self.lua.eval("Vector3Util.angle()"), "ang")
        self.assertEqual(self.lua.eval("Vector3Util.dotXYZ(2)"), 2)
        self.assertEqual(self.lua.eval("Vector3Util.crossY(2)"), 2)  # the device's value
        self.assertEqual(self.stat("vector3.dotXYZ")["equal"], 1)
        self.assertEqual(self.stat("vector3.crossY")["value"], 1)


# --- SIM-10 step 5: the A* twin, with toy classes in a bare Lua runtime
class AStarTwin(unittest.TestCase):
    def setUp(self):
        try:
            from lupa import lua54
        except ImportError:
            self.skipTest("lupa missing")
        self.lua = lua54.LuaRuntime()
        self.lua.execute("DRAWS = 0; ed = {rand = function() DRAWS = DRAWS + 1; return 0.5 end}")
        self.lua.execute(native.COMPARE_CORE)
        self.lua.execute("CMP.label = 'b1'")
        self.lua.execute("""
          LOG = {}
          -- the device class: Search answers what the test sets in DEV_PATH
          ed.AStarPathCpp = {
            New = function(cfg) return setmetatable({cfg = cfg}, {__index = ed.AStarPathCpp}) end,
            InitIgnoreBlockType = function(self, t) self.ignore = t end,
            InitBasicSkillData = function(self, r, c) self.radius = r end,
            Search = function(self, ...) LOG[#LOG + 1] = 'dev'; return DEV_PATH end,
            Release = function(self) self.released = true end,
          }
          -- the Lua class: Search answers TWIN_PATH, optionally calls a map function or draws
          ed.AStarPath = {
            New = function(cfg) return setmetatable({cfg = cfg}, {__index = ed.AStarPath}) end,
            InitIgnoreBlockType = function(self, t) self.ignore = t end,
            InitBasicSkillData = function(self, r, c) self.radius = r - 1 end,
            Search = function(self, ...)
              LOG[#LOG + 1] = {...}
              if TWIN_DRAW then ed.rand() end
              if TWIN_MAP then ed.BattleMapMgr.class.Block({}, 1) end
              if TWIN_RAISE then error('twin boom') end
              return TWIN_PATH
            end,
          }
          ed.CreateBattlePathSearch = function(cfg) return ed.AStarPathCpp.New(cfg) end
          ed.BattleMapMgr = {class = {}}
          ed.BattleMapMgr.class.Block = CMP.pair('map.Block', function(self, x) return x end, function() return function(self, x) return x end end, 2)
          DEV_PATH = {{1, 2}, {2, 3}}
          TWIN_PATH = {{1, 2}, {2, 3}}
          CMP.install_astar()
        """)

    def stat(self, key="astar.Search"):
        s = self.lua.eval(f"CMP.st['{key}']")
        return {k: s[k] for k in native.COMPARE_FIELDS}

    def make(self):
        return self.lua.eval("ed.CreateBattlePathSearch({unitIgnoreBlockType = 1})")

    def test_equal_paths_count_equal_and_the_twin_draws_nothing(self):
        s = self.make()
        r = self.lua.eval("function(s) return s:Search(1, 2, 3, 4, 5, false) end")(s)
        self.assertEqual(r[1][1], 1)
        st = self.stat()
        self.assertEqual((st["calls"], st["equal"]), (1, 1))
        self.assertEqual(self.lua.eval("DRAWS"), 0)

    def test_the_device_value_is_returned_and_a_path_difference_is_class_value_with_a_sample(self):
        self.lua.execute("TWIN_PATH = {{1, 2}, {2, 4}}")
        s = self.make()
        r = self.lua.eval("function(s) return s:Search(1, 2, 3, 4, 5, false) end")(s)
        self.assertEqual(r[2][2], 3)  # the device's cell
        self.assertEqual(self.stat()["value"], 1)
        sample = self.lua.eval("CMP.samples['astar.Search'][1]")
        self.assertEqual((sample["label"], sample["class"], sample["args"]), ("b1", "value", "1 2 3 4 5 false"))
        self.assertIn("2,3", sample["dev"])
        self.assertIn("2,4", sample["host"])
        self.assertEqual(self.lua.eval("CMP.bat.b1['astar.Search']"), 1)

    def test_nil_against_nil_is_equal_and_nil_against_a_path_is_not(self):
        self.lua.execute("DEV_PATH = nil; TWIN_PATH = nil")
        s = self.make()
        call = self.lua.eval("function(s) return s:Search(1, 2, 3, 4, 5, true) end")
        self.assertIsNone(call(s))
        self.assertEqual(self.stat()["equal"], 1)
        self.lua.execute("TWIN_PATH = {{1, 1}}")
        call(s)
        self.assertEqual(self.stat()["value"], 1)

    def test_flag_true_reaches_both_sides(self):
        s = self.make()
        self.lua.eval("function(s) return s:Search(1, 2, 3, 4, 5, true) end")(s)
        self.assertEqual(self.lua.eval("LOG[2][6]"), True)
        self.assertEqual(self.lua.eval("LOG[2][1]"), 1)

    def test_a_twin_that_draws_is_an_error(self):
        from lupa import lua54
        self.lua.execute("TWIN_DRAW = true")
        s = self.make()
        with self.assertRaisesRegex(lua54.LuaError, "astar twin drew 1 times"):
            self.lua.eval("function(s) return s:Search(1, 2, 3, 4, 5, false) end")(s)
        self.assertEqual(self.lua.eval("CMP.twin"), None)
        self.assertEqual(self.lua.eval("ed.rand == nil"), False)

    def test_a_twin_that_raises_is_class_error_and_the_device_path_still_returns(self):
        self.lua.execute("TWIN_RAISE = true")
        s = self.make()
        r = self.lua.eval("function(s) return s:Search(1, 2, 3, 4, 5, false) end")(s)
        self.assertEqual(r[1][1], 1)
        self.assertEqual(self.stat()["error"], 1)
        self.assertEqual(self.lua.eval("CMP.twin"), None)

    def test_basic_skill_data_reinitialised_mid_battle_reaches_the_twin_with_the_same_arguments(self):
        s = self.make()
        twin = self.lua.eval("function(d) return CMP.twins[d] end")(s)
        self.lua.eval("function(s) s:InitBasicSkillData(5, 'cfg'); s:InitIgnoreBlockType(7) end")(s)
        self.assertEqual((s["radius"], s["ignore"]), (5, 7))
        self.assertEqual((twin["radius"], twin["ignore"]), (4, 7))  # the Lua class subtracts 1 itself
        self.lua.eval("function(s) s:InitBasicSkillData(9, 'cfg') end")(s)
        self.assertEqual((s["radius"], twin["radius"]), (9, 8))

    def test_a_released_searcher_drops_its_twin(self):
        s = self.make()
        self.assertEqual(self.lua.eval("function() local n = 0 for _ in pairs(CMP.twins) do n = n + 1 end return n end")(), 1)
        self.lua.eval("function(s) s:Release() end")(s)
        self.assertEqual(self.lua.eval("function() local n = 0 for _ in pairs(CMP.twins) do n = n + 1 end return n end")(), 0)
        self.assertEqual(s["released"], True)
        # a released searcher's Search is the device's alone: not counted
        self.lua.eval("function(s) return s:Search(1, 2, 3, 4, 5, false) end")(s)
        self.assertEqual(self.stat()["calls"], 0)

    def test_map_calls_the_twin_makes_go_to_the_twin_column(self):
        self.lua.execute("TWIN_MAP = true")
        s = self.make()
        self.lua.eval("function(s) return s:Search(1, 2, 3, 4, 5, false) end")(s)
        self.lua.eval("function() ed.BattleMapMgr.class.Block({}, 3) end")()
        m = self.stat("map.Block")
        self.assertEqual((m["twin_calls"], m["twin_equal"], m["calls"], m["equal"]), (1, 1, 1, 1))

    def test_the_twin_table_is_weak(self):
        s = self.make()
        self.assertEqual(self.lua.eval("getmetatable(CMP.twins).__mode"), "k")
        del s


# --- SIM-10 step 7g: the SmoothPath twin, with toy natives in a bare Lua runtime
class SmoothPathTwin(unittest.TestCase):
    def setUp(self):
        try:
            from lupa import lua54
        except ImportError:
            self.skipTest("lupa missing")
        self.lua = lua54.LuaRuntime()
        self.lua.execute("DRAWS = 0; ed = {rand = function() DRAWS = DRAWS + 1; return 0.5 end}")
        self.lua.execute(native.COMPARE_CORE)
        self.lua.execute("CMP.label = 'b1'")
        self.lua.execute("""
          local function cls(tag)
            return {
              create = function() return {tag = tag, pts = {}, loop = false} end,
              destroy = function(o) o.dead = true end,
              setWaypoints = function(o, list) for i = 1, #list do o.pts[#o.pts + 1] = list[i] end end,
              setLoop = function(o, v) o.loop = v end,
              pathLength = function(o) return #o.pts * 2.5 end,
              evaluatePositionXYZByDistance = function(o, d) return d, d + 1, d + 2 end,
              evaluateOrientationForwardByDistance = function(o, d, x, y, z) return x, y, z end,
              printWaypoints = function() return 'native print' end,
            }
          end
          NATIVE_SP = cls('dev')
          HOST_SP = cls('host')
        """)

    def install(self):
        self.lua.execute("CMP.install_sp()")

    def stat(self, key="sp.pathLength"):
        s = self.lua.eval(f"CMP.st['{key}']")
        return {k: s[k] for k in native.COMPARE_FIELDS}

    def made(self, n=2):
        pts = ", ".join(["{1, 2, 3, 0}"] * n)
        return self.lua.eval(f"function() local h = SmoothPath.create(); SmoothPath.setWaypoints(h, {{{pts}}}); return h end")()

    def length(self, h):
        return self.lua.eval("function(h) return SmoothPath.pathLength(h) end")(h)

    def test_create_makes_a_twin_and_waypoints_and_loop_go_to_both(self):
        self.install()
        h = self.made(3)
        self.lua.eval("function(h) SmoothPath.setLoop(h, true) end")(h)
        self.assertEqual((h["loop"], len(h["pts"])), (True, 3))
        twin = self.lua.eval("function(h) return CMP.sptwins[h] end")(h)
        self.assertEqual((twin["tag"], twin["loop"], len(twin["pts"])), ("host", True, 3))
        self.assertEqual(h["tag"], "dev")

    def test_equal_calls_are_counted_and_the_game_gets_the_device_values(self):
        self.install()
        h = self.made(2)
        self.assertEqual(self.length(h), 5.0)
        self.assertEqual(self.lua.eval("function(h) return SmoothPath.evaluatePositionXYZByDistance(h, 4) end")(h), (4, 5, 6))
        self.assertEqual(self.lua.eval("function(h) return SmoothPath.evaluateOrientationForwardByDistance(h, 1, 7, 8, 9) end")(h), (7, 8, 9))
        for key in ("sp.pathLength", "sp.evaluatePositionXYZByDistance", "sp.evaluateOrientationForwardByDistance"):
            st = self.stat(key)
            self.assertEqual((st["calls"], st["equal"]), (1, 1), key)

    def test_a_stub_host_side_is_reported_as_value_and_the_device_value_returns(self):
        self.lua.execute("HOST_SP.pathLength = function() return 0.0 end")
        self.install()
        h = self.made(2)
        self.assertEqual(self.length(h), 5.0)
        st = self.stat()
        self.assertEqual((st["calls"], st["equal"], st["value"]), (1, 0, 1))
        self.assertEqual(self.lua.eval("CMP.samples['sp.pathLength'][1].class"), "value")

    def test_a_twin_error_is_class_error_and_not_raised(self):
        self.lua.execute("HOST_SP.pathLength = function() error('twin boom') end")
        self.install()
        h = self.made(2)
        self.assertEqual(self.length(h), 5.0)
        st = self.stat()
        self.assertEqual((st["calls"], st["error"]), (1, 1))

    def test_a_twin_that_fails_to_be_made_leaves_the_handle_early(self):
        self.lua.execute("HOST_SP.create = function() error('no twin') end")
        self.install()
        h = self.made(2)
        self.assertEqual(self.length(h), 5.0)
        st = self.stat()
        self.assertEqual((st["calls"], st["early"]), (0, 1))

    def test_a_handle_with_no_twin_is_early_and_still_runs_the_device(self):
        self.install()
        h = self.lua.eval("NATIVE_SP.create()")  # made without the wrapper
        self.lua.eval("function(h) NATIVE_SP.setWaypoints(h, {{1, 2, 3, 0}}) end")(h)
        self.assertEqual(self.length(h), 2.5)
        st = self.stat()
        self.assertEqual((st["calls"], st["early"]), (0, 1))

    def test_nan_against_nan_is_equal(self):
        self.lua.execute("NATIVE_SP.pathLength = function() return 0/0 end; HOST_SP.pathLength = function() return 0/0 end")
        self.install()
        h = self.made(2)
        self.length(h)
        st = self.stat()
        self.assertEqual((st["calls"], st["equal"]), (1, 1))

    def test_a_device_error_raises_and_both_sides_raising_is_equal(self):
        self.lua.execute("NATIVE_SP.pathLength = function() error('dev boom', 0) end; "
                         "HOST_SP.pathLength = function() error('host boom', 0) end")
        self.install()
        h = self.made(2)
        with self.assertRaises(Exception) as cm:
            self.length(h)
        self.assertIn("dev boom", str(cm.exception))
        st = self.stat()
        self.assertEqual((st["calls"], st["equal"]), (1, 1))

    def test_destroy_drops_the_twin_and_other_fields_pass_through(self):
        self.install()
        h = self.made(2)
        self.lua.eval("function(h) SmoothPath.destroy(h) end")(h)
        self.assertEqual(h["dead"], True)
        self.assertIsNone(self.lua.eval("function(h) return CMP.sptwins[h] end")(h))
        self.assertEqual(self.lua.eval("SmoothPath.printWaypoints()"), "native print")

    def test_calls_made_while_another_is_compared_go_straight_to_the_device(self):
        self.install()
        h = self.made(2)
        self.lua.execute("CMP.phase = 'host'")
        self.assertEqual(self.length(h), 5.0)
        self.lua.execute("CMP.phase = nil")
        self.assertEqual(self.stat()["calls"], 0)

    def test_no_host_side_lists_the_uncompared_natives_with_counts(self):
        dev = native.Device(None, None)
        dev.native_calls = {"SmoothPath.pathLength": 3, "QuaternionUtil.slerp": 2, "BattleMapData.markUse": 5}
        self.assertEqual(dev.no_host_side(), {"BattleMapData.markUse": 5, "QuaternionUtil.slerp": 2})


class RecordsCompare(unittest.TestCase):
    """tools.check_native records (SIM-10 step 6) on a synthetic store and fake players: no game data."""

    @staticmethod
    def store(rows, rechecks, top=10):
        import sqlite3
        con = sqlite3.connect(":memory:")
        con.executescript(
            "CREATE TABLE records (record_id, bt_version, blob); CREATE TABLE blobs (sha256, kind, data);"
            "CREATE TABLE record_meta (key, value); CREATE TABLE record_checks (record_id, engine_digest, verdict);")
        con.execute("INSERT INTO record_meta VALUES ('max_bt_version', ?)", (str(top),))
        for rid, ver, data in rows:
            con.execute("INSERT INTO records VALUES (?,?,?)", (rid, ver, rid))
            con.execute("INSERT INTO blobs VALUES (?,?,?)", (rid, "r", data))
        con.executemany("INSERT INTO record_checks VALUES (?,?,?)", rechecks)
        return con

    @staticmethod
    def load(blob):
        return blob, (int(blob[:1]), 0, 0, [])  # the blob is "<result>..."

    @staticmethod
    def player(results, calls=None):
        """results: {blob: result code, or an Exception}; the engine output for a message (its blob)."""
        def play(msg):
            if calls is not None:
                calls.append(msg)
            r = results[msg]
            if isinstance(r, Exception):
                raise r
            return {"result": r}
        return play

    def run_check(self, con, digest, host, dev, limit=None):
        from tools import check_native
        return check_native.records_check(con, digest, self.load, host, dev, limit, log=lambda *a, **k: None)

    def test_matrix_candidates_and_error_modes(self):
        rows = [(b"1a", 10, b"1a"), (b"1b", 10, b"1b"), (b"2c", 10, b"2c"), (b"1d", 9, b"1d"),
                (b"1e", 10, b"1e"), (b"1f", 10, b"1f")]
        # 1a: exact under D (not a candidate); 1b-1e: not exact; 1f has no row under D
        checks = [(b"1a", "D", "exact"), (b"1b", "D", "winner"), (b"2c", "D", "no"), (b"1d", "D", "winner"),
                  (b"1e", "D", "winner"), (b"1a", "OTHER", "winner"), (b"1f", "OTHER", "no")]
        con = self.store(rows, checks)
        # outcomes are (result, 0, 0, []): exact needs the damage and rounds equal too, so the fakes give result only
        # 1b host: right -> exact; 2c host: wrong result -> no; 1d on an old version:
        # wrong result -> unverifiable; 1e: the host raises -> error
        host = self.player({b"1b": 1, b"2c": 1, b"1d": 2, b"1e": RuntimeError("lua")})
        dev = self.player({b"2c": 2, b"1d": 2, b"1e": 1})
        res = self.run_check(con, "D", host, dev)
        self.assertEqual(res["candidates"], 4)
        self.assertEqual(res["host"], {"exact": 1, "winner": 0, "unverifiable": 1, "no": 1, "error": 1})
        self.assertEqual(res["non_exact"], 3)
        self.assertEqual(res["matrix"]["no"]["exact"], 1)  # 2c: the device gives result 2, as recorded
        self.assertEqual(res["matrix"]["unverifiable"]["unverifiable"], 1)
        self.assertEqual(res["matrix"]["error"]["exact"], 1)
        self.assertEqual(res["device_exact"], 2)

    def test_a_record_of_the_hotfix_files_version_plays_with_it(self):
        from gamelab import hotfix
        from tools import check_native
        con = self.store([(b"1a", 10, b"1a"), (b"1b", 9, b"1b")], [])
        got = {"host": [], "device": []}

        def player(name):
            return lambda msg, *mode: got[name].append((msg, *mode)) or {"result": 2}
        check_native.records_check(con, None, self.load, player("host"), player("device"), log=lambda *a, **k: None,
                                   pack=hotfix.Versions(9, "with", "plain"))
        self.assertEqual(got, dict.fromkeys(("host", "device"), [(b"1a",), (b"1b", "auto")]))

    def test_a_device_error_is_counted_and_the_run_goes_on(self):
        rows = [(b"1a", 10, b"1a"), (b"1b", 10, b"1b")]
        con = self.store(rows, [])
        host = self.player({b"1a": 2, b"1b": 2})
        dev = self.player({b"1a": RuntimeError("boom"), b"1b": 1})
        res = self.run_check(con, None, host, dev)  # no digest: every record is a candidate
        self.assertEqual(res["candidates"], 2)
        self.assertEqual(res["matrix"]["no"]["error"], 1)
        self.assertEqual(res["matrix"]["no"]["exact"], 1)
        self.assertEqual(res["device_exact"], 1)

    def test_exact_host_records_are_not_played_on_the_device(self):
        con = self.store([(b"1a", 10, b"1a")], [])
        calls = []
        res = self.run_check(con, None, self.player({b"1a": 1}), self.player({b"1a": 1}, calls))
        self.assertEqual((res["non_exact"], res["device_exact"], calls), (0, 0, []))

    def test_a_digest_with_no_rows_selects_nothing(self):
        con = self.store([(b"1a", 10, b"1a")], [(b"1a", "OTHER", "winner")])
        self.assertEqual(self.run_check(con, "D", self.player({}), self.player({}))["candidates"], 0)

    def test_the_store_is_opened_read_only_and_a_missing_store_stops(self):
        import io
        import sqlite3
        from contextlib import redirect_stdout
        from tools import check_native
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "battles.db"
            sqlite3.connect(db).execute("CREATE TABLE t (x)").connection.close()
            ro = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            with self.assertRaises(sqlite3.OperationalError):
                ro.execute("INSERT INTO t VALUES (1)")
            ro.close()
            buf = io.StringIO()
            with redirect_stdout(buf), mock.patch.object(check_native.host, "available", return_value=True), \
                    mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": d}):
                self.assertEqual(check_native.records_main(str(Path(d) / "nothere"), None), 1)
            self.assertIn("no store at", buf.getvalue())
            self.assertEqual(sqlite3.connect(db).execute("SELECT COUNT(*) FROM t").fetchone()[0], 0)
