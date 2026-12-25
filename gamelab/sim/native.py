"""The device's native battle helpers, run under a CPU emulator (SIM-10).

Why. The client runs hex, map, path and Vector3 helpers as native C++ (`igame::BattleHexgonUtil`,
`BattleMapData`, `BattleAStarPath`, ...) behind Lua wrappers; `gamelab.sim.host` stands in for them in Lua. This module puts
the device's own machine code in the loop: it maps the library into a unicorn ARM64 emulator and calls its functions
by symbol. The device is the Android `libigame.so` (ELF, from the APK; `GAMELAB_NATIVE_APK` overrides its path);
the iOS `UnityFramework` Mach-O (`GAMELAB_NATIVE_BINARY`) is kept as the reference build and for `selfcheck`.

libm: the library's libm imports (`sinf`, `cosf`, `sincosf`, `sqrt`, ...) are answered with the host Mac's libm
through ctypes, not with the Android phone's. A compare against the host's `f32(math.sin/cos)` therefore proves
equality with Apple's float libm on the inputs it saw; equality with the phone's libm is ASSUMED, not measured.

Evidence:
- The binary is thin arm64 with `__TEXT` at 0 and carries the `igame::...`, `luaopen_*` and `_lua_*` symbols.
  READ IN CODE (tools/rea_seeds.py docstring; symbol names in WORK/rea/native_parity/*.txt).
- Return layout of the hex helpers: a cube comes back as x0 low 32 = x, x0 high 32 = y, x1 low 32 = z; odd-r as x0 low
  = col, high = row. READ IN CODE (WORK/rea/native_parity/disasm_b037e8.txt 0xb03930-0xb03988).
- `sample_round_v1` is `floor(v + 0.5 + 1e-8)` in double. READ IN CODE (LD-6, SIM-7; llvm-objdump 0xa77480).

The Lua C API: a Python value stack per native call, code hooks on every defined `_lua_*` / `_luaL_*`
symbol (their first instruction is overwritten with `ret`, the hook acts on the stack), and `open_module`, which runs a
game `luaopen_*` and returns the function table it leaves in a global. READ IN CODE (llvm-objdump of the six
`luaopen_*`): each calls only `lua_createtable`, `lua_pushstring`, `lua_pushcclosure` (0 upvalues), `lua_rawset`,
`lua_pushinteger` and `lua_setglobal`; none calls `luaL_setfuncs`. `luaL_setfuncs` stays unimplemented on purpose.
Lua errors a native raises are `LuaError`.
`Table` keys are (type, value), so `true` and `1` are different keys; a float key with an integer value becomes the
integer, as in Lua. shortcut: `luaL_error` does not format its varargs (the format string is the message). `lua_pcallk` ignores the
message handler.

The image is mapped at its link addresses (`IMAGE_BASE = 0`), so every pointer the file
stores (vtables, data slots) is already right and no rebase or bind opcode is decoded. Pages below the first section of
the segment at 0 are not mapped, so a null or small read faults. Imports are reached through their pointer slots, patched
to a dispatch page above the image; the stubs run as the linker wrote them. `operator new` / `delete` (`__Znwm`,
`__Znam`, `__ZdlPv`, `__ZdaPv` and their other forms) are hooked to the shim's allocator: the binary's own allocator is
engine code, ASSUMED not to affect results. `lua_*` at REGISTRY_INDEX acts on `Machine.registry`.

Not done here, on purpose: no Mach-O loading into this process (a crash there is unsandboxed), no rebase or bind
decoding, no initialisers.

shortcut: every segment is mapped read-write-execute; the image is a check tool, not a sandbox for the binary.
Deterministic: no wall clock, no `random`; the allocator and the dispatch table depend on call order only.
"""
import bisect
import ctypes
import hashlib
import io
import os
import re
import struct
import sys
import zipfile
from pathlib import Path

from gamelab import paths

IMAGE_BASE = 0  # link addresses: every stored pointer is already right
HEAP_BASE = 0x200000000
STACK_TOP = 0x300000000
STACK_SIZE = 1 << 20
SENTINEL = 0x100007000  # LR of a top-level call; above every segment; execution stops when the pc reaches it
DISPATCH = 0x100008000  # one `ret` per import name; a code hook runs the Python implementation
DISPATCH_SLOTS = 0x2000
BUDGET = 50_000_000

MH_MAGIC_64 = 0xFEEDFACF
FAT_MAGIC = 0xCAFEBABE
CPU_TYPE_ARM64 = 0x0100000C
LC_SEGMENT_64, LC_SYMTAB, LC_DYSYMTAB = 0x19, 0x2, 0xB
S_NON_LAZY_SYMBOL_POINTERS, S_LAZY_SYMBOL_POINTERS, S_SYMBOL_STUBS = 6, 7, 8
RET = 0xD65F03C0
TLS_PAGE = 0x100006000  # TPIDR_EL0 points here: the stack protector reads [tp + 0x28]; below SENTINEL, above every segment

ELF_MAGIC = b"\x7fELF"
ZIP_MAGIC = b"PK\x03\x04"
APK_MEMBER = "lib/arm64-v8a/libigame.so"
PT_LOAD, PT_DYNAMIC = 1, 2
SHT_DYNSYM = 11
# dynamic tags the loader reads or must refuse (READ IN CODE: elf.h; the measured library uses only the accepted ones)
DT_NULL, DT_PLTRELSZ, DT_HASH, DT_STRTAB, DT_SYMTAB, DT_RELA, DT_RELASZ, DT_RELAENT = 0, 2, 4, 5, 6, 7, 8, 9
DT_REL, DT_RELSZ, DT_PLTREL, DT_JMPREL, DT_RELRSZ, DT_RELR, DT_RELRENT = 17, 18, 20, 23, 35, 36, 37
DT_REFUSED = {DT_REL: "DT_REL", DT_RELSZ: "DT_RELSZ", DT_RELRSZ: "DT_RELRSZ", DT_RELR: "DT_RELR",
              DT_RELRENT: "DT_RELRENT", 0x6000000F: "DT_ANDROID_REL", 0x60000010: "DT_ANDROID_RELSZ",
              0x60000011: "DT_ANDROID_RELA", 0x60000012: "DT_ANDROID_RELASZ", 0x6FFFE000: "DT_ANDROID_RELR",
              0x6FFFE001: "DT_ANDROID_RELRSZ", 0x6FFFE003: "DT_ANDROID_RELRENT"}
R_AARCH64_ABS64, R_AARCH64_GLOB_DAT, R_AARCH64_JUMP_SLOT, R_AARCH64_RELATIVE = 257, 1025, 1026, 1027


class NativeError(Exception):
    """Any refusal of the image or the emulator; the message names the thing."""


def binary_path(build="ios"):
    """The build's override variable, else the first existing binary of the build under the work folder or `afk-work/`:
    `ios` is the UnityFramework (the default; GAMELAB_NATIVE_BINARY), `android` the APK that holds `libigame.so`
    (GAMELAB_NATIVE_APK). Each variable applies to its own build only."""
    env = os.environ.get("GAMELAB_NATIVE_BINARY" if build == "ios" else "GAMELAB_NATIVE_APK")
    if env:
        return Path(env).expanduser()
    if build == "ios":
        rels = [Path("ios-ipa/x/Payload/AFKJourney.app/Frameworks/UnityFramework.framework/UnityFramework")]
    elif build == "android":
        rels = [Path("apk-x/split_config.arm64_v8a.apk"), Path("android/apk/split_config.arm64_v8a.apk")]
    else:
        raise NativeError(f"unknown build {build!r} (ios or android)")
    roots = [paths.work_dir(), paths.main_checkout().parent / "afk-work"]
    candidates = [r / rel for r in roots for rel in rels]
    for c in candidates:
        if c.is_file():
            return c
    return candidates[0]


def available(build="ios"):
    return binary_path(build).is_file()


class Image:
    """A 64-bit little-endian Mach-O (its arm64 slice when fat): segments, defined symbols, import slots."""

    def __init__(self):
        self.data = b""
        self.segments = []  # dicts: name, vmaddr, vmsize, fileoff, filesize, sections
        self.format = "macho"  # or "elf"
        self.sha256 = ""  # set by `load`
        self.symbols = {}  # name -> unslid address
        self.imports = []  # (kind, unslid address, import name); kind "stub" or "ptr"
        self._addrs = []
        self._names = []

    @classmethod
    def load(cls, path):
        path = Path(path)
        try:
            raw = path.read_bytes()
        except OSError as e:
            raise NativeError(f"cannot read {path}: {e}") from e
        label = str(path)
        if raw[:4] == ZIP_MAGIC:  # an APK: the library is read in memory, never extracted
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    raw = z.read(APK_MEMBER)
            except KeyError as e:
                raise NativeError(f"{label}: zip has no member {APK_MEMBER}") from e
            except zipfile.BadZipFile as e:
                raise NativeError(f"{label}: bad zip: {e}") from e
            label = f"{label}!{APK_MEMBER}"
            if raw[:4] != ELF_MAGIC:
                raise NativeError(f"{label}: member is not an ELF")
        img = cls.parse_elf(raw, label) if raw[:4] == ELF_MAGIC else cls.parse(raw, label)
        img.sha256 = hashlib.sha256(raw).hexdigest()  # of the library or Mach-O bytes, not of the APK
        return img

    @classmethod
    def parse_elf(cls, raw, label="<bytes>"):
        """A 64-bit little-endian AArch64 shared object as one flat image: each PT_LOAD's file bytes at its vaddr,
        the rest zero, relocations applied. Exposed as one segment at 0 whose only
        section starts at 0x1000, so page 0 stays unmapped."""
        if len(raw) < 64 or raw[:4] != ELF_MAGIC:
            raise NativeError(f"{label}: not an ELF (header truncated)")
        if raw[4] != 2:
            raise NativeError(f"{label}: not 64-bit ELF (EI_CLASS {raw[4]})")
        if raw[5] != 1:
            raise NativeError(f"{label}: not little-endian ELF (EI_DATA {raw[5]})")
        etype, machine = struct.unpack("<HH", raw[16:20])
        if machine != 183:
            raise NativeError(f"{label}: ELF machine {machine} is not AArch64 (183)")
        if etype != 3:
            raise NativeError(f"{label}: ELF type {etype} is not ET_DYN (3)")
        phoff, shoff = struct.unpack("<QQ", raw[32:48])
        phentsize, phnum, shentsize, shnum = struct.unpack("<HHHH", raw[54:62])
        if phentsize != 56 or phoff + 56 * phnum > len(raw):
            raise NativeError(f"{label}: program header table is malformed or past the file")
        loads, dynamic = [], None
        for i in range(phnum):
            ptype, _fl, off, vaddr, _pa, filesz, memsz, _al = struct.unpack(
                "<IIQQQQQQ", raw[phoff + 56 * i:phoff + 56 * i + 56])
            if ptype == PT_LOAD:
                if filesz > memsz:
                    raise NativeError(f"{label}: PT_LOAD {i} has filesz {filesz:#x} > memsz {memsz:#x}")
                if off + filesz > len(raw):
                    raise NativeError(f"{label}: PT_LOAD {i} runs past the file ({off + filesz:#x} > {len(raw):#x})")
                loads.append((vaddr, off, filesz, memsz))
            elif ptype == PT_DYNAMIC:
                dynamic = (vaddr, memsz)
        if not loads:
            raise NativeError(f"{label}: no PT_LOAD")
        top = max(v + m for v, _o, _f, m in loads)
        size = (top + 0xFFF) & ~0xFFF
        flat = bytearray(size)
        for vaddr, off, filesz, _memsz in loads:
            flat[vaddr:vaddr + filesz] = raw[off:off + filesz]
        if dynamic is None:
            raise NativeError(f"{label}: no PT_DYNAMIC")

        def inside(addr, n):
            return any(v <= addr and addr + n <= v + m for v, _o, _f, m in loads)

        def tag_table(vaddr, memsz):
            out = {}
            for i in range(memsz // 16):
                tag, val = struct.unpack("<qQ", flat[vaddr + 16 * i:vaddr + 16 * i + 16])
                if tag == DT_NULL:
                    break
                out.setdefault(tag, val)
            return out

        if not inside(dynamic[0], dynamic[1]):
            raise NativeError(f"{label}: PT_DYNAMIC lies outside every load")
        dyn = tag_table(*dynamic)
        for tag, name in DT_REFUSED.items():
            if tag in dyn:
                raise NativeError(f"{label}: dynamic tag {name} is not supported (only plain RELA)")
        if DT_SYMTAB not in dyn or DT_STRTAB not in dyn:
            raise NativeError(f"{label}: no " + ("DT_SYMTAB" if DT_SYMTAB not in dyn else "DT_STRTAB"))
        if dyn.get(DT_RELAENT, 24) != 24:
            raise NativeError(f"{label}: DT_RELAENT {dyn[DT_RELAENT]} is not 24")
        if dyn.get(DT_PLTREL, DT_RELA) != DT_RELA:
            raise NativeError(f"{label}: DT_PLTREL {dyn[DT_PLTREL]} is not DT_RELA")
        symtab, strtab = dyn[DT_SYMTAB], dyn[DT_STRTAB]
        nsyms = None
        if DT_HASH in dyn and inside(dyn[DT_HASH], 8):
            nsyms = struct.unpack("<II", flat[dyn[DT_HASH]:dyn[DT_HASH] + 8])[1]
        elif shoff and shentsize == 64 and shoff + 64 * shnum <= len(raw):
            for i in range(shnum):
                sh = struct.unpack("<IIQQQQIIQQ", raw[shoff + 64 * i:shoff + 64 * i + 64])
                if sh[1] == SHT_DYNSYM:
                    nsyms = sh[5] // 24
                    break
        if nsyms is None:
            raise NativeError(f"{label}: no symbol count (no DT_HASH, no SHT_DYNSYM section)")
        if not inside(symtab, 24 * nsyms) or not inside(strtab, 1):
            raise NativeError(f"{label}: symbol or string table lies outside every load")

        def cstr(at):
            end = flat.find(b"\0", at)
            if end < 0:
                raise NativeError(f"{label}: unterminated string at {at:#x}")
            return bytes(flat[at:end]).decode("utf-8", "replace")

        syms = []  # (name, defined, value)
        for i in range(nsyms):
            name, _info, _other, shndx, value, _sz = struct.unpack("<IBBHQQ", flat[symtab + 24 * i:symtab + 24 * i + 24])
            syms.append((cstr(strtab + name) if name else "", shndx != 0, value))
        img = cls()
        img.format = "elf"
        for name, defined, value in syms[1:]:
            if defined and name:
                img.symbols.setdefault("_" + name, value)
        pairs = sorted((a, n) for n, a in img.symbols.items())
        img._addrs = [a for a, _ in pairs]
        img._names = [n for _, n in pairs]
        tables = []
        if DT_RELA in dyn:
            tables.append(("DT_RELA", dyn[DT_RELA], dyn.get(DT_RELASZ, 0)))
        if DT_JMPREL in dyn:
            tables.append(("DT_JMPREL", dyn[DT_JMPREL], dyn.get(DT_PLTRELSZ, 0)))
        for what, start, nbytes in tables:
            if nbytes % 24 or not inside(start, nbytes):
                raise NativeError(f"{label}: {what} table ({nbytes} bytes at {start:#x}) is malformed or outside every load")
            for k in range(nbytes // 24):
                r_off, info, addend = struct.unpack("<QQq", flat[start + 24 * k:start + 24 * k + 24])
                rtype, rsym = info & 0xFFFFFFFF, info >> 32
                if rtype not in (R_AARCH64_ABS64, R_AARCH64_GLOB_DAT, R_AARCH64_JUMP_SLOT, R_AARCH64_RELATIVE):
                    raise NativeError(f"{label}: relocation type {rtype} at {r_off:#x} is not ABS64/GLOB_DAT/JUMP_SLOT/RELATIVE")
                if not inside(r_off, 8):
                    raise NativeError(f"{label}: relocation at {r_off:#x} lies outside every load")
                if rtype == R_AARCH64_RELATIVE:
                    flat[r_off:r_off + 8] = struct.pack("<Q", addend & 0xFFFFFFFFFFFFFFFF)
                    continue
                if rsym >= len(syms):
                    raise NativeError(f"{label}: relocation at {r_off:#x} names symbol {rsym} of {len(syms)}")
                name, defined, value = syms[rsym]
                if defined:
                    flat[r_off:r_off + 8] = struct.pack("<Q", (value + addend) & 0xFFFFFFFFFFFFFFFF)
                else:
                    if addend:
                        raise NativeError(f"{label}: relocation at {r_off:#x} to undefined {name} has addend {addend}")
                    img.imports.append(("ptr", r_off, "_" + name))
        img.data = bytes(flat)
        img.segments.append({"name": "ELF", "vmaddr": 0, "vmsize": size, "fileoff": 0, "filesize": size,
                             "sections": [{"name": "image", "addr": 0x1000, "size": size - 0x1000, "offset": 0x1000,
                                           "type": 0, "reserved1": 0, "reserved2": 0}]})
        return img

    @classmethod
    def parse(cls, raw, label="<bytes>"):
        if len(raw) < 8:
            raise NativeError(f"{label}: not a Mach-O (too short)")
        if struct.unpack(">I", raw[:4])[0] == FAT_MAGIC:
            (n,) = struct.unpack(">I", raw[4:8])
            found = None
            for i in range(n):
                cpu, _sub, off, size, _al = struct.unpack(">iiIII", raw[8 + 20 * i:28 + 20 * i])
                if cpu & 0xFFFFFFFF == CPU_TYPE_ARM64:
                    found = raw[off:off + size]
            if found is None:
                raise NativeError(f"{label}: fat Mach-O has no arm64 slice")
            raw = found
        if len(raw) < 32 or struct.unpack("<I", raw[:4])[0] != MH_MAGIC_64:
            raise NativeError(f"{label}: not a 64-bit little-endian Mach-O")
        cpu, _sub, _ft, ncmds, _size, _flags, _res = struct.unpack("<iiIIIII", raw[4:32])
        if cpu & 0xFFFFFFFF != CPU_TYPE_ARM64:
            raise NativeError(f"{label}: Mach-O cputype {cpu:#x} is not arm64")
        img = cls()
        img.data = raw
        off = 32
        symtab = dysym = None
        for _ in range(ncmds):
            cmd, size = struct.unpack("<II", raw[off:off + 8])
            if cmd == LC_SEGMENT_64:
                name, vmaddr, vmsize, fileoff, filesize, _mp, _ip, nsects, _fl = struct.unpack(
                    "<16sQQQQiiII", raw[off + 8:off + 72])
                seg = {"name": name.rstrip(b"\0").decode(), "vmaddr": vmaddr, "vmsize": vmsize, "fileoff": fileoff,
                       "filesize": filesize, "sections": []}
                for s in range(nsects):
                    o = off + 72 + 80 * s
                    sn, sg, addr, ssize, soff, _al, _ro, _nr, flags, r1, r2, _r3 = struct.unpack(
                        "<16s16sQQIIIIIIII", raw[o:o + 80])
                    seg["sections"].append({"name": sn.rstrip(b"\0").decode(), "addr": addr, "size": ssize,
                                            "offset": soff, "type": flags & 0xFF, "reserved1": r1, "reserved2": r2})
                img.segments.append(seg)
            elif cmd == LC_SYMTAB:
                symtab = struct.unpack("<IIII", raw[off + 8:off + 24])
            elif cmd == LC_DYSYMTAB:
                f = struct.unpack("<18I", raw[off + 8:off + 80])
                dysym = (f[12], f[13])  # indirectsymoff, nindirectsyms
            off += size
        syms = []  # (name, n_type, value)
        if symtab:
            symoff, nsyms, stroff, strsize = symtab
            strtab = raw[stroff:stroff + strsize]
            for i in range(nsyms):
                strx, ntype, _sect, _desc, value = struct.unpack("<IBBHQ", raw[symoff + 16 * i:symoff + 16 * i + 16])
                end = strtab.find(b"\0", strx)
                syms.append((strtab[strx:end].decode("utf-8", "replace"), ntype, value))
        for name, ntype, value in syms:
            if not ntype & 0xE0 and ntype & 0x0E == 0x0E:
                img.symbols.setdefault(name, value)
        pairs = sorted((a, n) for n, a in img.symbols.items())
        img._addrs = [a for a, _ in pairs]
        img._names = [n for _, n in pairs]
        if dysym:
            ioff, ni = dysym
            indirect = struct.unpack(f"<{ni}I", raw[ioff:ioff + 4 * ni])
            for seg in img.segments:
                for sec in seg["sections"]:
                    t = sec["type"]
                    if t == S_SYMBOL_STUBS:
                        width, kind = sec["reserved2"], "stub"
                    elif t in (S_NON_LAZY_SYMBOL_POINTERS, S_LAZY_SYMBOL_POINTERS):
                        width, kind = 8, "ptr"
                    else:
                        continue
                    if width <= 0:
                        raise NativeError(f"{label}: section {sec['name']} has slot size {width}")
                    for k in range(sec["size"] // width):
                        idx = indirect[sec["reserved1"] + k]
                        if idx >= 0x40000000 or idx >= len(syms):  # INDIRECT_SYMBOL_LOCAL / ABS
                            continue
                        img.imports.append((kind, sec["addr"] + k * width, syms[idx][0]))
        return img

    def symbol_at(self, addr):
        """`name+0x…` for the nearest defined symbol at or below an unslid address, or the bare address."""
        i = bisect.bisect_right(self._addrs, addr) - 1
        if i < 0:
            return f"{addr:#x}"
        return f"{self._names[i]}+{addr - self._addrs[i]:#x}"


_LUA_SPACE = " \t\n\v\f\r"
_LUA_DEC_INT = re.compile(r"[+-]?[0-9]+\Z")
_LUA_DEC_FLOAT = re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
_LUA_HEX_INT = re.compile(r"([+-]?)0[xX]([0-9a-fA-F]+)\Z")


def _str_to_number(s):
    """Lua 5.4 `lua_stringtonumber` closely: surrounding whitespace is ignored; decimal and hex (`0x10`) integers
    are integers (a decimal one that overflows 64 bits becomes a float, a hex one wraps); decimals and exponents are
    floats; `nan`, `inf`, `1_0` and hex floats are not numbers (None). shortcut: hex floats (`0x1p4`) are refused."""
    s = s.strip(_LUA_SPACE)
    m = _LUA_HEX_INT.match(s)
    if m:
        v = int(m.group(2), 16) & 0xFFFFFFFFFFFFFFFF
        v = -v & 0xFFFFFFFFFFFFFFFF if m.group(1) == "-" else v
        return v - (1 << 64) if v >= 1 << 63 else v
    if _LUA_DEC_INT.match(s):
        v = int(s)
        return v if -(1 << 63) <= v < 1 << 63 else float(v)
    if _LUA_DEC_FLOAT.match(s):
        return float(s)
    return None


def _libm():
    lib = ctypes.CDLL(None)
    table = {}
    for n in ("sin cos tan asin acos atan sinh cosh tanh exp exp2 expm1 log log2 log10 log1p sqrt floor ceil round "
              "trunc fabs cbrt").split():
        f = getattr(lib, n)
        f.restype, f.argtypes = ctypes.c_double, [ctypes.c_double]
        g = getattr(lib, n + "f")
        g.restype, g.argtypes = ctypes.c_float, [ctypes.c_float]
        table["_" + n], table["_" + n + "f"] = (1, f), (1, g)
    for n in "atan2 pow fmod hypot".split():
        f = getattr(lib, n)
        f.restype, f.argtypes = ctypes.c_double, [ctypes.c_double] * 2
        g = getattr(lib, n + "f")
        g.restype, g.argtypes = ctypes.c_float, [ctypes.c_float] * 2
        table["_" + n], table["_" + n + "f"] = (2, f), (2, g)
    return table


def _d_bits(x):
    return struct.unpack("<Q", struct.pack("<d", x))[0]


def _bits_d(b):
    return struct.unpack("<d", struct.pack("<Q", b & 0xFFFFFFFFFFFFFFFF))[0]


def _s_bits(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def _bits_s(b):
    return struct.unpack("<f", struct.pack("<I", b & 0xFFFFFFFF))[0]


def s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


class LuaError(Exception):
    """A Lua error raised by a native (`lua_error`, `luaL_error`, a failed `luaL_check*`); `.value` is the Lua value."""

    def __init__(self, value):
        super().__init__(value)
        self.value = value


class Table:
    """A table a native creates. Keys are held by (type, value), so `true` and `1` differ; a float key with an integer
    value becomes the integer, as in Lua. A nil value deletes the key. `metatable` is set by `lua_setmetatable`."""
    metatable = None

    def __init__(self):
        self._d = {}

    @staticmethod
    def _norm(k):
        return int(k) if isinstance(k, float) and k.is_integer() else k

    @classmethod
    def _slot(cls, k):
        k = cls._norm(k)
        return (type(k).__name__, k), k

    def __setitem__(self, k, v):
        slot, k = self._slot(k)
        if v is None:
            self._d.pop(slot, None)
        else:
            self._d[slot] = (k, v)

    def __getitem__(self, k):
        return self._d[self._slot(k)[0]][1]

    def get(self, k, default=None):
        hit = self._d.get(self._slot(k)[0])
        return default if hit is None else hit[1]

    def pop(self, k, default=None):
        hit = self._d.pop(self._slot(k)[0], None)
        return default if hit is None else hit[1]

    def __contains__(self, k):
        return self._slot(k)[0] in self._d

    def __len__(self):
        return len(self._d)

    def keys(self):
        return [k for k, _ in self._d.values()]

    def __iter__(self):
        return iter(self.keys())

    def items(self):
        return list(self._d.values())

    def values(self):
        return [v for _, v in self._d.values()]


class CFunction:
    """A native C function pushed by `lua_pushcclosure` (no upvalues); `addr` is unslid."""

    def __init__(self, addr):
        self.addr = addr

    def __eq__(self, other):
        return isinstance(other, CFunction) and other.addr == self.addr

    def __hash__(self):
        return hash(("CFunction", self.addr))

    def __repr__(self):
        return f"CFunction({self.addr:#x})"


class Userdata:
    """A block `lua_newuserdatauv` allocated in emulated memory; `addr` is the emulated address."""

    def __init__(self, addr):
        self.addr = addr

    def __eq__(self, other):
        return isinstance(other, Userdata) and other.addr == self.addr

    def __hash__(self):
        return hash(("Userdata", self.addr))

    def __repr__(self):
        return f"Userdata({self.addr:#x})"

    metatable = None  # set by `lua_setmetatable`


LUA_TYPE_NAMES = ("nil", "boolean", "userdata", "number", "string", "table", "function", "userdata", "thread")
REGISTRY_INDEX = -1001000
MODULE_CLASSES = {"BattleMapData": "BattleMapData", "BattleAStarPath": "BattleAStarPath",
                  "BattleHexgonUtil": "BattleHexgonUtil", "SmoothPath": "SmoothPath", "Vector3Util": "Vector3Util",
                  "QuaternionUtil": "QuaternionUtil"}  # global name -> igame class (READ IN CODE)


def modules(image):
    """Global name -> its `luaopen_*` symbol: the one defined symbol starting `__ZN5igame<len><Class>` that contains
    `luaopen_`. None or several is an error that lists the candidates."""
    out = {}
    for glob, cls in MODULE_CLASSES.items():
        prefix = f"__ZN5igame{len(cls)}{cls}"
        found = sorted(n for n in image.symbols if n.startswith(prefix) and "luaopen_" in n)
        if len(found) != 1:
            raise NativeError(f"{glob}: expected one luaopen symbol starting {prefix}, found {found or 'none'}")
        out[glob] = found[0]
    return out


def _lua_kind(v):
    """Lua type number of a stack value (0 nil .. 8 thread)."""
    if v is None:
        return 0
    if isinstance(v, bool):
        return 1
    if isinstance(v, (int, float)):
        return 3
    if isinstance(v, str):
        return 4
    if isinstance(v, Table):
        return 5
    if isinstance(v, CFunction):
        return 6
    if isinstance(v, Userdata):
        return 7
    from lupa import lua54
    kind = lua54.lua_type(v)
    if kind is not None:
        return {"table": 5, "function": 6, "userdata": 7, "thread": 8}[kind]
    raise NativeError(f"value {v!r} has no Lua type")


class Machine:
    """The image in a unicorn ARM64 CPU, with libc imports answered in Python."""

    def __init__(self, image, budget=BUDGET, imports=None, lua=None):
        from unicorn import (Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ_UNMAPPED,
                             UC_HOOK_MEM_WRITE_UNMAPPED, UC_HOOK_MEM_FETCH_UNMAPPED, UC_PROT_ALL)
        from unicorn import arm64_const as c
        self._c = c
        self.image = image
        self.budget = budget
        self.uc = uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        uc.reg_write(c.UC_ARM64_REG_CPACR_EL1, 3 << 20)  # FP and SIMD are off at reset
        for seg in image.segments:
            if seg["name"] in ("__LINKEDIT", "__PAGEZERO") or not seg["vmsize"]:
                continue
            if IMAGE_BASE + seg["vmaddr"] + seg["vmsize"] > SENTINEL:
                raise NativeError(f"segment {seg['name']} ends at {IMAGE_BASE + seg['vmaddr'] + seg['vmsize']:#x}, "
                                  f"above the call sentinel {SENTINEL:#x}")
            start = seg["vmaddr"]
            if start == 0:  # the header page and everything below the first section stay unmapped: null reads fault
                first = min((sec["addr"] for sec in seg["sections"] if sec["size"]), default=None)
                if first is None or first < 0x1000:
                    raise NativeError(f"segment {seg['name']} at 0 has "
                                      + ("no sections" if first is None else f"a section at {first:#x}, in page 0"))
                start = first & ~0xFFF
            end = IMAGE_BASE + seg["vmaddr"] + ((seg["vmsize"] + 0xFFF) & ~0xFFF)
            uc.mem_map(IMAGE_BASE + start, end - IMAGE_BASE - start, UC_PROT_ALL)
            skip = start - seg["vmaddr"]
            if seg["filesize"] > skip:
                uc.mem_write(IMAGE_BASE + start, image.data[seg["fileoff"] + skip:
                                                            seg["fileoff"] + min(seg["filesize"], seg["vmsize"])])
        uc.mem_map(SENTINEL & ~0xFFF, 0x1000, UC_PROT_ALL)
        uc.mem_write(SENTINEL, struct.pack("<I", RET))
        uc.mem_map(STACK_TOP - STACK_SIZE, STACK_SIZE, UC_PROT_ALL)
        uc.mem_map(TLS_PAGE, 0x1000, UC_PROT_ALL)
        uc.reg_write(c.UC_ARM64_REG_TPIDR_EL0, TLS_PAGE)
        self._heap_end = HEAP_BASE
        self._heap_next = HEAP_BASE
        self._sizes = {}
        self._free = {}
        self._libm = _libm()
        self.imports = {}
        self._install_imports()
        if imports:
            self.imports.update(imports)
        names = sorted({n for _k, _a, n in image.imports} | set(self.imports))
        if len(names) > DISPATCH_SLOTS:
            raise NativeError(f"{len(names)} imports do not fit the dispatch page")
        self._slot = {n: DISPATCH + 4 * i for i, n in enumerate(names)}
        self._import_at = {a: n for n, a in self._slot.items()}
        end = DISPATCH + 4 * max(len(names), 1)
        uc.mem_map(DISPATCH, (end - DISPATCH + 0xFFF) & ~0xFFF, UC_PROT_ALL)
        uc.mem_write(DISPATCH, struct.pack("<I", RET) * max(len(names), 1))
        has_slot = {n for k, _a, n in image.imports if k == "ptr"}
        for kind, addr, name in image.imports:
            if kind == "stub":  # left as the linker wrote it: it loads its pointer slot
                if name not in has_slot:
                    raise NativeError(f"stub for {name} at {addr:#x} has no pointer slot")
            else:
                uc.mem_write(IMAGE_BASE + addr, struct.pack("<Q", self._slot[name]))
        self._running = False
        self._pending = None
        self._unmapped = None
        self.registry = Table()  # LUA_REGISTRYINDEX
        self.registry_writes = 0
        self.log_calls = 0  # calls of igame::_log (hooked, never run)
        self.lua = lua  # the lupa runtime `lua_getglobal` reads and `lua_pcallk` calls into
        self._frames = []
        self._set_log = []  # (name, value) of every lua_setglobal, never written to the runtime
        self.global_names = {}  # luaopen symbol -> the global name it registered
        self._lua_api = {}
        self._install_lua_api()
        self.L = self.malloc(64)  # the lua_State* natives get; opaque to them
        uc.hook_add(UC_HOOK_CODE, self._on_code, begin=DISPATCH, end=DISPATCH + 4 * max(len(names), 1))
        uc.hook_add(UC_HOOK_MEM_READ_UNMAPPED | UC_HOOK_MEM_WRITE_UNMAPPED | UC_HOOK_MEM_FETCH_UNMAPPED,
                    self._on_unmapped)

    # --- registers and memory
    def reg(self, name):
        return self.uc.reg_read(getattr(self._c, f"UC_ARM64_REG_{name.upper()}"))

    def set_reg(self, name, value):
        self.uc.reg_write(getattr(self._c, f"UC_ARM64_REG_{name.upper()}"), value)

    def read(self, addr, n):
        return bytes(self.uc.mem_read(addr, n))

    def write(self, addr, data):
        self.uc.mem_write(addr, bytes(data))

    def pc_symbol(self, pc):
        if IMAGE_BASE <= pc < IMAGE_BASE + (1 << 32):
            return self.image.symbol_at(pc - IMAGE_BASE)
        return f"{pc:#x}"

    # --- allocator
    def malloc(self, n):
        from unicorn import UC_PROT_ALL
        size = max((n + 15) & ~15, 16)
        stack = self._free.get(size)
        if stack:
            addr = stack.pop()
        else:
            if self._heap_next + size > self._heap_end:
                chunk = max(1 << 24, (size + 0xFFF) & ~0xFFF)
                self.uc.mem_map(self._heap_end, chunk, UC_PROT_ALL)
                self._heap_end += chunk
            addr = self._heap_next
            self._heap_next += size
        self._sizes[addr] = size
        self.uc.mem_write(addr, bytes(size))  # calloc-clean, so reuse is deterministic
        return addr

    def free(self, addr):
        if addr == 0:
            return
        size = self._sizes.pop(addr, None)
        if size is None:
            raise NativeError(f"free of {addr:#x}, which is not a live allocation")
        self._free.setdefault(size, []).append(addr)

    def realloc(self, addr, n):
        if addr == 0:
            return self.malloc(n)
        old = self._sizes.get(addr)
        if old is None:
            raise NativeError(f"realloc of {addr:#x}, which is not a live allocation")
        new = self.malloc(n)
        self.write(new, self.read(addr, min(old, n)))
        self.free(addr)
        return new

    # --- imports
    def _install_imports(self):
        def ret(m, v):
            m.set_reg("x0", v & 0xFFFFFFFFFFFFFFFF)

        def cstr(m, p):
            out = bytearray()
            while True:
                b = m.read(p + len(out), 1)
                if b == b"\0":
                    return bytes(out)
                out += b

        imp = self.imports
        imp["_malloc"] = lambda m: ret(m, m.malloc(m.reg("x0")))
        imp["_calloc"] = lambda m: ret(m, m.malloc(m.reg("x0") * m.reg("x1")))
        imp["_realloc"] = lambda m: ret(m, m.realloc(m.reg("x0"), m.reg("x1")))
        imp["_free"] = lambda m: m.free(m.reg("x0"))
        imp["__Znwm"] = imp["__Znam"] = imp["_malloc"]
        imp["__ZdlPv"] = imp["__ZdaPv"] = imp["_free"]
        imp["_bzero"] = lambda m: m.write(m.reg("x0"), bytes(m.reg("x1"))) if m.reg("x1") else None

        def memcpy(m):
            d, s, n = m.reg("x0"), m.reg("x1"), m.reg("x2")
            if n:
                m.write(d, m.read(s, n))
            ret(m, d)

        imp["_memcpy"] = imp["_memmove"] = memcpy
        imp["_memset"] = lambda m: (m.write(m.reg("x0"), bytes([m.reg("x1") & 0xFF]) * m.reg("x2")) if m.reg("x2")
                                    else None, ret(m, m.reg("x0")))[1]

        def memcmp(m):
            n = m.reg("x2")
            a, b = (m.read(m.reg("x0"), n), m.read(m.reg("x1"), n)) if n else (b"", b"")
            ret(m, (a > b) - (a < b))

        imp["_memcmp"] = memcmp
        imp["_strlen"] = lambda m: ret(m, len(cstr(m, m.reg("x0"))))
        # Android's fortified variants: the extra size argument is ignored (READ IN CODE: bionic <string.h> contract)
        imp["___memcpy_chk"] = imp["___memmove_chk"] = memcpy
        imp["___memset_chk"] = imp["_memset"]
        imp["___strlen_chk"] = imp["_strlen"]
        # Android's liblog: counted like igame::_log, nothing printed
        imp["___android_log_print"] = imp["___android_log_write"] = lambda m: (
            setattr(m, "log_calls", m.log_calls + 1), ret(m, 0))[1]

        def strcmp(m):
            a, b = cstr(m, m.reg("x0")), cstr(m, m.reg("x1"))
            ret(m, (a > b) - (a < b))

        imp["_strcmp"] = strcmp

        # C++ function-local statics (Itanium ABI, single thread): acquire returns 1 when the initialiser must run
        imp["___cxa_guard_acquire"] = lambda m: ret(m, 1 if m.read(m.reg("x0"), 1) == b"\0" else 0)
        imp["___cxa_guard_release"] = lambda m: m.write(m.reg("x0"), b"\1")

        # one thread: every pthread mutex and attribute call succeeds and does nothing
        for n in ("mutexattr_init", "mutexattr_settype", "mutexattr_destroy", "mutex_init", "mutex_lock",
                  "mutex_trylock", "mutex_unlock", "mutex_destroy"):
            imp["_pthread_" + n] = lambda m: ret(m, 0)

        imp["___cxa_atexit"] = lambda m: ret(m, 0)  # the process never exits here: destructors are never run

        def abort(m):
            raise NativeError(f"abort() called from {m.pc_symbol(m.reg('x30'))}")

        def stack_fail(m):
            raise NativeError(f"__stack_chk_fail called from {m.pc_symbol(m.reg('x30'))}")

        imp["_abort"], imp["___stack_chk_fail"] = abort, stack_fail
        # Apple libm entry points of the same names, through ctypes (sin and cos computed separately may differ)
        lib = ctypes.CDLL(None)

        class _Pair(ctypes.Structure):
            _fields_ = [("a", ctypes.c_double), ("b", ctypes.c_double)]

        class _PairF(ctypes.Structure):
            _fields_ = [("a", ctypes.c_float), ("b", ctypes.c_float)]

        if hasattr(lib, "__exp10"):
            fn = getattr(lib, "__exp10")
            fn.restype, fn.argtypes = ctypes.c_double, [ctypes.c_double]
            imp["___exp10"] = lambda m, fn=fn: m.set_reg("d0", _d_bits(fn(_bits_d(m.reg("d0")))))
        if hasattr(lib, "__sincos_stret"):
            fn = getattr(lib, "__sincos_stret")
            fn.restype, fn.argtypes = _Pair, [ctypes.c_double]

            def sincos(m, fn=fn):
                r = fn(_bits_d(m.reg("d0")))
                m.set_reg("d0", _d_bits(r.a))
                m.set_reg("d1", _d_bits(r.b))

            imp["___sincos_stret"] = sincos

            def sincos_ptr(m, fn=fn):  # Android: sincos(x, double *sin, double *cos)
                r = fn(_bits_d(m.reg("d0")))
                m.write(m.reg("x0"), struct.pack("<d", r.a))
                m.write(m.reg("x1"), struct.pack("<d", r.b))

            imp["_sincos"] = sincos_ptr
        if hasattr(lib, "__sincosf_stret"):
            fn = getattr(lib, "__sincosf_stret")
            fn.restype, fn.argtypes = _PairF, [ctypes.c_float]

            def sincosf(m, fn=fn):
                r = fn(_bits_s(m.reg("d0")))
                m.set_reg("d0", _s_bits(r.a))
                m.set_reg("d1", _s_bits(r.b))

            imp["___sincosf_stret"] = sincosf

            def sincosf_ptr(m, fn=fn):  # Android: sincosf(x, float *sin, float *cos)
                r = fn(_bits_s(m.reg("d0")))
                m.write(m.reg("x0"), struct.pack("<f", r.a))
                m.write(m.reg("x1"), struct.pack("<f", r.b))

            imp["_sincosf"] = sincosf_ptr
        for name, (nargs, fn) in self._libm.items():
            is_f = name.endswith("f") and name[:-1] in self._libm
            if is_f:
                imp[name] = (lambda fn, nargs: lambda m: m.set_reg(
                    "d0", _s_bits(fn(*[_bits_s(m.reg(f"d{i}")) for i in range(nargs)]))))(fn, nargs)
            else:
                imp[name] = (lambda fn, nargs: lambda m: m.set_reg(
                    "d0", _d_bits(fn(*[_bits_d(m.reg(f"d{i}")) for i in range(nargs)]))))(fn, nargs)

    def _on_code(self, uc, address, size, user):
        if self._pending is not None:
            return
        name = self._import_at.get(address)
        impl = self.imports.get(name)
        try:
            if impl is None:
                raise NativeError(f"import {name} has no Python implementation "
                                  f"(called from {self.pc_symbol(self.reg('x30'))})")
            impl(self)
        except BaseException as e:  # unicorn would swallow it; re-raised after emu_start
            self._pending = e
            uc.emu_stop()

    def _on_unmapped(self, uc, access, address, size, value, user):
        self._unmapped = (access, address, size)
        return False

    # --- the Lua C API (SIM-10)
    def _frame(self, what):
        if not self._frames:
            raise NativeError(f"{what} called outside Machine.lua_call")
        return self._frames[-1]

    def _pos(self, idx, what="index"):
        """0-based position of a stack index, or None when it is not a valid slot."""
        st = self._frame(what)
        if idx <= REGISTRY_INDEX:
            raise NotImplementedError(f"pseudo-index {idx} ({what})")
        if idx > 0:
            return idx - 1 if idx <= len(st) else None
        if idx < 0:
            return len(st) + idx if -idx <= len(st) else None
        return None

    def _get(self, idx):
        p = self._pos(idx)
        return None if p is None else self._frame("get")[p]

    def _need(self, idx, what):
        p = self._pos(idx)
        if p is None:
            raise NativeError(f"{what}: stack index {idx} is not valid (top is {len(self._frame(what))})")
        return p

    def _push(self, v):
        self._frame("push").append(v)

    def _pop(self, n=1):
        st = self._frame("pop")
        if n > len(st):
            raise NativeError(f"pop of {n} from a stack of {len(st)}")
        out = st[len(st) - n:]
        del st[len(st) - n:]
        return out

    def _cstr(self, p):
        out = bytearray()
        while True:
            b = self.read(p + len(out), 1)
            if b == b"\0":
                return bytes(out).decode("utf-8", "replace")
            out += b

    def _lua_fn(self, name):
        if self.lua is None:
            raise NativeError(f"{name} needs a Lua runtime (Machine(lua=...))")
        return self.lua.eval(name)

    def _tget(self, t, k, raw):
        if isinstance(t, Table):
            return t.get(k)
        if _lua_kind(t) != 5:
            raise LuaError(f"attempt to index a {LUA_TYPE_NAMES[_lua_kind(t)]} value")
        return self._lua_fn("rawget")(t, k) if raw else t[k]

    def _tset(self, t, k, v, raw):
        if isinstance(t, Table):
            if v is None:
                t.pop(k)
            else:
                t[k] = v
            return
        if _lua_kind(t) != 5:
            raise LuaError(f"attempt to index a {LUA_TYPE_NAMES[_lua_kind(t)]} value")
        if raw:
            self._lua_fn("rawset")(t, k, v)
        else:
            t[k] = v

    def to_lua(self, v):
        """A `Table` a native built, as a Lua table (recursively); everything else as it is. Call after the emulator
        returned: the natives mutate `Table`s, never Lua tables, while they run."""
        if isinstance(v, Table):
            if self.lua is None:
                raise NativeError("to_lua needs a Lua runtime (Machine(lua=...))")
            t = self.lua.table()
            for k, x in v.items():
                t[k] = self.to_lua(x)
            return t
        return v

    @staticmethod
    def _number(v):
        if isinstance(v, bool):
            return None
        if isinstance(v, (int, float)):
            return v
        if isinstance(v, str):
            return _str_to_number(v)
        return None

    def _typename(self, idx):
        p = self._pos(idx)
        return "no value" if p is None else LUA_TYPE_NAMES[_lua_kind(self._frame("typename")[p])]

    def _arg_error(self, idx, expected, extra=None):
        st = self._frame("check")
        n = idx if idx > 0 else len(st) + idx + 1
        got = extra or self._typename(idx)
        return LuaError(f"bad argument #{n} to '?' ({expected} expected, got {got})")

    def _install_lua_api(self):
        from unicorn import UC_HOOK_CODE
        ret = lambda v: self.set_reg("x0", v & 0xFFFFFFFFFFFFFFFF)
        reg, s64 = self.reg, lambda v: v - (1 << 64) if v & (1 << 63) else v
        idx = lambda r="x1": s32(reg(r))
        api = {}

        def gettop():
            ret(len(self._frame("lua_gettop")))

        def settop():
            st, i = self._frame("lua_settop"), idx()
            n = i if i >= 0 else len(st) + i + 1
            if n < 0:
                raise NativeError(f"lua_settop({i}) below the bottom of a stack of {len(st)}")
            if n > len(st):
                st.extend([None] * (n - len(st)))
            else:
                del st[n:]

        def type_():
            p = self._pos(idx())
            ret(-1 if p is None else _lua_kind(self._frame("lua_type")[p]))  # LUA_TNONE

        def toboolean():
            v = self._get(idx())
            ret(0 if v is None or v is False else 1)

        def write_isnum(ok):
            if reg("x2"):
                self.write(reg("x2"), struct.pack("<i", 1 if ok else 0))

        def tonumberx():
            v = self._number(self._get(idx()))
            write_isnum(v is not None)
            self.set_reg("d0", _d_bits(float(v) if v is not None else 0.0))

        def tointegerx():
            v = self._number(self._get(idx()))
            if isinstance(v, float):
                v = int(v) if v.is_integer() and abs(v) < 2 ** 63 else None
            write_isnum(v is not None)
            ret(v or 0)

        def checkinteger():
            i = idx()
            v = self._number(self._get(i))
            if isinstance(v, float):
                if not v.is_integer() or abs(v) >= 2 ** 63:
                    raise self._arg_error(i, "number", "number has no integer representation")
                v = int(v)
            if v is None:
                raise self._arg_error(i, "number")
            ret(v)

        def checknumber():
            i = idx()
            v = self._number(self._get(i))
            if v is None:
                raise self._arg_error(i, "number")
            self.set_reg("d0", _d_bits(float(v)))

        def pointer_of():
            v = self._get(idx())
            ret(v.addr if isinstance(v, Userdata) else 0)

        def newuserdatauv():
            u = Userdata(self.malloc(reg("x1")))
            self._push(u)
            ret(u.addr)

        api["_lua_gettop"], api["_lua_settop"], api["_lua_type"], api["_lua_toboolean"] = gettop, settop, type_, toboolean
        api["_lua_tonumberx"], api["_lua_tointegerx"] = tonumberx, tointegerx
        api["_luaL_checkinteger"], api["_luaL_checknumber"] = checkinteger, checknumber
        api["_lua_topointer"] = api["_lua_touserdata"] = pointer_of
        api["_lua_newuserdatauv"] = newuserdatauv
        api["_lua_pushnil"] = lambda: self._push(None)
        api["_lua_pushboolean"] = lambda: self._push(bool(s32(reg("x1"))))
        api["_lua_pushinteger"] = lambda: self._push(s64(reg("x1")))
        api["_lua_pushnumber"] = lambda: self._push(_bits_d(reg("d0")))

        def pushstring():
            p = reg("x1")
            if not p:
                self._push(None)
                ret(0)
                return
            self._push(self._cstr(p))
            ret(p)  # ASSUMED: callers do not use the interned copy's address

        api["_lua_pushstring"] = pushstring
        api["_lua_pushvalue"] = lambda: self._push(self._frame("lua_pushvalue")[self._need(idx(), "lua_pushvalue")])

        def pushcclosure():
            if reg("x2"):
                raise NotImplementedError(f"lua_pushcclosure with {reg('x2')} upvalues "
                                          f"(called from {self.pc_symbol(reg('x30'))})")
            self._push(CFunction(reg("x1") - IMAGE_BASE))

        api["_lua_pushcclosure"] = pushcclosure
        api["_lua_createtable"] = lambda: self._push(Table())

        def table_at(what):
            if idx() == REGISTRY_INDEX:
                return self.registry
            return self._frame(what)[self._need(idx(), what)]

        def written(t):
            if t is self.registry:
                self.registry_writes += 1

        def rawset():
            t = table_at("lua_rawset")
            k, v = self._pop(2)
            written(t)
            self._tset(t, k, v, True)

        def rawseti():
            t = table_at("lua_rawseti")
            (v,) = self._pop()
            self._tset(t, s64(reg("x2")), v, True)

        def rawget():
            t = table_at("lua_rawget")
            (k,) = self._pop()
            v = self._tget(t, k, True)
            self._push(v)
            ret(_lua_kind(v))

        def rawgeti():
            v = self._tget(table_at("lua_rawgeti"), s64(reg("x2")), True)
            self._push(v)
            ret(_lua_kind(v))

        def getfield():
            v = self._tget(table_at("lua_getfield"), self._cstr(reg("x2")), False)
            self._push(v)
            ret(_lua_kind(v))

        def setfield():
            t = table_at("lua_setfield")
            (v,) = self._pop()
            written(t)
            self._tset(t, self._cstr(reg("x2")), v, False)

        def rawlen():
            v = self._get(idx())
            if isinstance(v, str):
                ret(len(v.encode("utf-8")))
            elif isinstance(v, Table):
                n = 0
                while (n + 1) in v:
                    n += 1
                ret(n)
            elif _lua_kind(v) == 5:
                ret(self._lua_fn("rawlen")(v))
            else:
                ret(0)

        api["_lua_rawset"], api["_lua_rawseti"], api["_lua_rawget"], api["_lua_rawgeti"] = rawset, rawseti, rawget, rawgeti
        api["_lua_getfield"], api["_lua_setfield"], api["_lua_rawlen"] = getfield, setfield, rawlen

        def settable():
            t = table_at("lua_settable")
            k, v = self._pop(2)
            written(t)
            self._tset(t, k, v, False)

        def setmetatable():
            target = self._frame("lua_setmetatable")[self._need(idx(), "lua_setmetatable")]
            if not isinstance(target, (Userdata, Table)):
                raise NativeError(f"lua_setmetatable on a {LUA_TYPE_NAMES[_lua_kind(target)]} "
                                  f"(called from {self.pc_symbol(reg('x30'))})")
            (mt,) = self._pop()
            target.metatable = mt
            ret(1)

        def isinteger():
            v = self._get(idx())
            ret(1 if isinstance(v, int) and not isinstance(v, bool) else 0)

        api["_lua_settable"], api["_lua_setmetatable"], api["_lua_isinteger"] = settable, setmetatable, isinteger

        def getglobal():
            name = self._cstr(reg("x1"))
            for n, v in reversed(self._set_log):
                if n == name:
                    break
            else:
                if self.lua is None:
                    raise NativeError("lua_getglobal needs a Lua runtime (Machine(lua=...))")
                v = self.lua.globals()[name]
            self._push(v)
            ret(_lua_kind(v))

        def setglobal():
            (v,) = self._pop()
            self._set_log.append((self._cstr(reg("x1")), v))

        api["_lua_getglobal"], api["_lua_setglobal"] = getglobal, setglobal

        def pcallk():
            nargs, nres = s32(reg("x1")), s32(reg("x2"))
            args = self._pop(nargs) if nargs else []
            (fn,) = self._pop()
            if isinstance(fn, CFunction):
                raise NotImplementedError("lua_pcallk of a C function")
            pack = self._lua_fn("function(f, ...) return table.pack(pcall(f, ...)) end")
            r = pack(fn, *[self.to_lua(a) for a in args])
            if not r[1]:
                self._push(r[2])
                ret(2)
                return
            vals = [r[i] for i in range(2, r.n + 1)]
            if nres >= 0:
                vals = (vals + [None] * nres)[:nres]
            for v in vals:
                self._push(v)
            ret(0)

        api["_lua_pcallk"] = pcallk

        def lua_error():
            (v,) = self._pop()
            raise LuaError(v)

        def luaL_error():
            raise LuaError(self._cstr(reg("x1")))  # ASSUMED: the varargs are not formatted in

        api["_lua_error"], api["_luaL_error"] = lua_error, luaL_error
        def aligned(name):
            def f():
                raise NotImplementedError(f"{name} (called from {self.pc_symbol(reg('x30'))})")
            return f

        self._lua_api = api
        self._lua_at = {}
        for name, addr in self.image.symbols.items():
            if name.startswith(("_lua_", "_luaL_")):
                self._lua_at[IMAGE_BASE + addr] = name
            elif name.startswith(("__Znwm", "__Znam")):  # operator new / new[]: the shim's allocator
                self._lua_at[IMAGE_BASE + addr] = name
                api[name] = aligned(name) if "align_val_t" in name else (lambda: ret(self.malloc(reg("x0"))))
            elif name.startswith(("__ZdlPv", "__ZdaPv")):  # operator delete / delete[]
                self._lua_at[IMAGE_BASE + addr] = name
                api[name] = aligned(name) if "align_val_t" in name else (lambda: self.free(reg("x0")))
            elif name == "__ZN5igame4_logEPKcPcNS_3LOG8LogLevelEb":
                self._lua_at[IMAGE_BASE + addr] = name
                api[name] = lambda: setattr(self, "log_calls", self.log_calls + 1)
        for a in self._lua_at:
            self.write(a, struct.pack("<I", RET))  # the hook runs first; this `ret` returns to the caller
            self.uc.hook_add(UC_HOOK_CODE, self._on_lua, begin=a, end=a)

    def _on_lua(self, uc, address, size, user):
        if self._pending is not None:
            return
        name = self._lua_at[address]
        try:
            impl = self._lua_api.get(name)
            if impl is None:
                raise NotImplementedError(f"{name} (called from {self.pc_symbol(self.reg('x30'))})")
            impl()
        except BaseException as e:  # re-raised after emu_start, as for imports
            self._pending = e
            uc.emu_stop()

    def lua_call(self, cfunc, args=(), extra_ints=()):
        """Call a native C function with `args` on a fresh stack; returns its results (the last `w0` stack values).
        `extra_ints` go to x1.. (the real C API passes only L; tests of single API functions need arguments)."""
        frame = list(args)
        self._frames.append(frame)
        try:
            x0 = self.call(cfunc.addr if isinstance(cfunc, CFunction) else cfunc, ints=(self.L, *extra_ints))[0]
        finally:
            self._frames.pop()
        n = s32(x0)
        if n < 0 or n > len(frame):
            raise NativeError(f"{cfunc!r} returned {n} results with {len(frame)} values on its stack")
        return frame[len(frame) - n:] if n else []

    def open_module(self, symbol):
        """Run a `luaopen_*` and return the table it registers: a dict of field name -> CFunction or number. The global
        name it used is in `global_names[symbol]`. The runtime's globals are not written."""
        before = len(self._set_log)
        self.lua_call(symbol)
        made = self._set_log[before:]
        if len(made) != 1 or not isinstance(made[0][1], Table):
            raise NativeError(f"{symbol} set {[n for n, _ in made]} as globals; expected exactly one table")
        name, table = made[0]
        self.global_names[symbol] = name
        return dict(table)

    def module_tables(self):
        """Global name -> {field: CFunction or number} for every module table the library registers. On an ELF that is
        every table the exported `igame_module_register` sets as a global (a plain call: its return value is not a
        result count; numbers and other globals are ignored); on a Mach-O the six per-class `luaopen_*`."""
        if self.image.format != "elf":
            return {glob: self.open_module(sym) for glob, sym in modules(self.image).items()}
        if "_igame_module_register" not in self.image.symbols:
            raise NativeError("the library does not export igame_module_register")
        before = len(self._set_log)
        self._frames.append([])
        try:
            self.call("_igame_module_register", ints=(self.L,))
        finally:
            self._frames.pop()
        tables = {n: dict(v) for n, v in self._set_log[before:] if isinstance(v, Table)}
        if not tables:
            raise NativeError("igame_module_register set no table globals")
        return tables

    # --- calls
    def resolve(self, target):
        if isinstance(target, str):
            if target not in self.image.symbols:
                raise NativeError(f"unknown symbol {target}")
            return IMAGE_BASE + self.image.symbols[target]
        return IMAGE_BASE + target

    def call(self, target, ints=(), doubles=()):
        """Run one function to its return. ints go to x0-x7, doubles to d0-d7. Returns (x0, x1, d0)."""
        from unicorn import UcError
        c = self._c
        if self._running:
            raise NativeError("call while a call is running")
        if len(ints) > 8 or len(doubles) > 8:
            raise NativeError("at most 8 integer and 8 double arguments")
        pc = self.resolve(target)
        self._running, self._pending, self._unmapped = True, None, None
        try:
            for i in range(8):
                self.uc.reg_write(getattr(c, f"UC_ARM64_REG_X{i}"), (ints[i] if i < len(ints) else 0) & (2**64 - 1))
                self.uc.reg_write(getattr(c, f"UC_ARM64_REG_D{i}"), _d_bits(doubles[i]) if i < len(doubles) else 0)
            self.uc.reg_write(c.UC_ARM64_REG_SP, STACK_TOP - 0x100)
            self.uc.reg_write(c.UC_ARM64_REG_LR, SENTINEL)
            try:
                self.uc.emu_start(pc, SENTINEL, count=self.budget)
            except UcError as e:
                if self._pending is not None:
                    raise self._pending
                if self._unmapped is not None:
                    kind = {19: "read", 20: "write", 21: "fetch"}.get(self._unmapped[0], "access")
                    where = f"unmapped {kind} of {self._unmapped[1]:#x} at {self.pc_symbol(self.reg('pc'))}"
                    if self._unmapped[1] < 0x1000:  # a null or near-null pointer: say who called
                        where += f" called from {self.pc_symbol(self.reg('x30'))}"
                    raise NativeError(where) from e
                raise NativeError(f"emulator error {e} at {self.pc_symbol(self.reg('pc'))}") from e
            if self._pending is not None:
                raise self._pending
            if self.reg("pc") != SENTINEL:
                raise NativeError(f"budget of {self.budget} instructions exceeded in "
                                  f"{self.image.symbol_at(pc - IMAGE_BASE) if isinstance(target, int) else target}, "
                                  f"stopped at {self.pc_symbol(self.reg('pc'))}")
            return self.reg("x0"), self.reg("x1"), _bits_d(self.reg("d0"))
        finally:
            self._running = False


# --- device mode (SIM-10): the game's own natives under emulation behind the six Lua globals
_GLUE = """function(call)
  return function(mod, name)
    return function(...)
      local r = call(mod, name, table.pack(...))
      if r.fail then error(r.err, 0) end
      return table.unpack(r, 1, r.n)
    end
  end
end"""
_INDEX = "function(reads, name) return function(_, k) reads(name, k) end end"

COMPARE_FIELDS = ("calls", "equal", "value", "type", "nilfalse", "draws", "error", "zero", "early",
                  "twin_calls", "twin_equal")
# SIM-10. The device leads: every value the game sees is the native's. Beside each call the host's side runs and
# is compared with it; both see the same `ed.rand` values (the device draws real ones and records them, the host's side
# replays them), and a table argument is copied (shallow) before the device runs and compared after. A call made
# while another is being compared (a Lua original calling a compared helper) goes straight to that side and is not
# counted, so a tally is one per call the game makes. Classes of mismatch, worst first: value, nilfalse (nil against
# false), type (integer against float, same number), zero (0.0 against -0.0 only), draws (a different number of
# `ed.rand` draws), error (one side raised). Both sides raising counts as equal. Trailing nils are not told from missing results.
COMPARE_CORE = r"""
CMP = {st = {}, order = {}, bat = {}, samples = {}, nsamples = {}, counts = {}, label = "", phase = nil,
       hexorg = {}, hexhost = {}, maporg = {}, maphost = {}}
local CMP = CMP
local type, next, rawget, rawequal, select, pcall, error = type, next, rawget, rawequal, select, pcall, error
local mtype, pack, unpack, max = math.type, table.pack, table.unpack, math.max
local CAP = 200
local SEV = {zero = 0, type = 1, nilfalse = 2, value = 3}
local function worse(a, b)
  if a == nil then return b end
  if b == nil then return a end
  return SEV[a] >= SEV[b] and a or b
end
local function classify(a, b, depth)
  local ta, tb = type(a), type(b)
  if ta ~= tb then
    if (a == nil and b == false) or (a == false and b == nil) then return "nilfalse" end
    return "value"
  end
  if ta == "number" then
    if a ~= b then
      if a ~= a and b ~= b then return nil end
      return "value"
    end
    if mtype(a) ~= mtype(b) then return "type" end
    if a == 0 and mtype(a) == "float" and 1 / a ~= 1 / b then return "zero" end
    return nil
  elseif ta == "table" then
    if rawequal(a, b) or depth >= 6 then return nil end
    local r
    for k, v in next, a do r = worse(r, classify(v, rawget(b, k), depth + 1)) end
    for k, v in next, b do if rawget(a, k) == nil then r = worse(r, classify(nil, v, depth + 1)) end end
    return r
  end
  if not rawequal(a, b) then return "value" end
  return nil
end
CMP.classify = function(a, b) return classify(a, b, 0) end
local function ser(v, depth)
  local t = type(v)
  if t == "number" then
    if mtype(v) == "integer" then return string.format("%d", v) end
    local s = string.format("%.17g", v)
    if not s:find("[%.en]") then s = s .. ".0" end
    return s
  elseif t == "table" then
    if depth >= 2 then return "table" end
    local n, out = #v, {}
    for i = 1, math.min(n, 12) do out[i] = ser(v[i], depth + 1) end
    return "{" .. table.concat(out, ",") .. (n > 12 and ",.." or "") .. (n == 0 and next(v) ~= nil and "hash" or "") .. "}"
  elseif t == "string" then return "str"
  end
  return tostring(v)
end
local function serlist(p, from)
  local out = {}
  for i = from, p.n do out[#out + 1] = ser(p[i], 0) end
  return table.concat(out, " ")
end
local function serpath(p)
  if p == nil then return "nil" end
  if type(p) ~= "table" then return tostring(p) end
  local out = {}
  for i = 1, math.min(#p, 40) do
    local c = p[i]
    out[i] = type(c) == "table" and (ser(c[1], 1) .. "," .. ser(c[2], 1)) or ser(c, 1)
  end
  return #p .. ":" .. table.concat(out, " ") .. (#p > 40 and " .." or "")
end
local function stat(key)
  local s = CMP.st[key]
  if not s then
    s = {calls = 0, equal = 0, value = 0, type = 0, nilfalse = 0, draws = 0, error = 0, zero = 0, early = 0,
         twin_calls = 0, twin_equal = 0}
    CMP.st[key] = s
    CMP.order[#CMP.order + 1] = key
  end
  return s
end
local real_rand, rec, nrec, k, over = nil, {}, 0, 0, false
local function record_rand(...) local v = real_rand(...); nrec = nrec + 1; rec[nrec] = v; return v end
local function replay_rand() k = k + 1; if k > nrec then over = true; return 0 end return rec[k] end
-- pair(key, devf, hostget, from_arg): the compared wrapper. hostget() gives the host's side, or nil (then the call is
-- `early`: it is made and counted, not compared). Table arguments from position from_arg (default 1) are copied.
function CMP.pair(key, devf, hostget, from_arg)
  from_arg = from_arg or 1
  local s = stat(key)
  return function(...)
    local phase = CMP.phase
    if phase == "dev" then return devf(...) end
    local hostf = hostget()
    if phase == "host" then
      if hostf then return hostf(...) end
      return devf(...)
    end
    if not hostf or not ed or not ed.rand then s.early = s.early + 1; return devf(...) end
    local n = select("#", ...)
    local args = pack(...)
    local hargs, copied = {}, nil
    for i = 1, n do
      local v = args[i]
      if i >= from_arg and type(v) == "table" then
        local c = {}
        for kk, x in next, v do c[kk] = x end
        hargs[i] = c
        copied = copied or {}
        copied[#copied + 1] = i
      else
        hargs[i] = v
      end
    end
    local ed = ed
    real_rand = ed.rand
    nrec, k, over = 0, 0, false
    ed.rand = record_rand
    CMP.phase = "dev"
    local d = pack(pcall(devf, ...))
    ed.rand = replay_rand
    CMP.phase = "host"
    local h = pack(pcall(hostf, unpack(hargs, 1, n)))
    CMP.phase = nil
    ed.rand = real_rand
    local cls
    if d[1] ~= h[1] then cls = "error"
    elseif over or k ~= nrec then cls = "draws"
    elseif d[1] then
      for i = 2, max(d.n, h.n) do cls = worse(cls, classify(d[i], h[i], 0)) end
      if copied then
        for _, i in ipairs(copied) do cls = worse(cls, classify(args[i], hargs[i], 0)) end
      end
    end
    if CMP.twin then  -- made by an A* twin (step 5): counted in its own column, no mismatch classes or samples
      s.twin_calls = s.twin_calls + 1
      if cls == nil then s.twin_equal = s.twin_equal + 1 end
    elseif cls == nil then
      s.calls = s.calls + 1
      s.equal = s.equal + 1
    else
      s.calls = s.calls + 1
      s[cls] = s[cls] + 1
      local b = CMP.bat[CMP.label]
      if not b then b = {}; CMP.bat[CMP.label] = b end
      b[key] = (b[key] or 0) + 1
      local ns = CMP.nsamples[key] or 0
      if ns < CAP then
        CMP.nsamples[key] = ns + 1
        local list = CMP.samples[key]
        if not list then list = {}; CMP.samples[key] = list end
        list[ns + 1] = {label = CMP.label, class = cls, args = serlist(args, 1),
                        dev = d[1] and serlist(d, 2) or "error", host = h[1] and serlist(h, 2) or "error",
                        draws = tostring(nrec) .. "/" .. tostring(k)}
      end
    end
    if not d[1] then error(d[2], 0) end
    return unpack(d, 2, d.n)
  end
end
local V3 = {"distanceXYZ", "sqrDistanceXYZ", "dotXYZ", "sqrMagnitude", "crossY", "cross"}
function CMP.install_v3()
  local nat, hostv = NATIVE_V3, HOST_V3
  local W = setmetatable({}, {__index = nat})  -- version and angle pass through
  for _, name in ipairs(V3) do
    W[name] = CMP.pair("vector3." .. name, nat[name], function() return hostv[name] end)
  end
  Vector3Util = W
end
-- SIM-10 step 7g. The native SmoothPath, compared against host.SMOOTH_NATIVE (NATIVE_SP, HOST_SP). `create` also makes a
-- host twin, kept by the device handle in a weak-key table; setWaypoints and setLoop go to both; destroy drops it.
-- pathLength and the two evaluations run the device, then the twin (CMP.phase "host", so the Vector3Util the twin calls is
-- the host's side), and are tallied as sp.<name>. A handle with no twin is `early`. The twin's failure is class `error`;
-- the game always gets the device's values (or the device's error).
local SPCMP = {"pathLength", "evaluatePositionXYZByDistance", "evaluateOrientationForwardByDistance"}
function CMP.install_sp()
  local nat, hostsp = NATIVE_SP, HOST_SP
  local twins = setmetatable({}, {__mode = "k"})
  CMP.sptwins = twins
  local W = setmetatable({}, {__index = nat})  -- printWaypoints and anything else pass through
  W.create = function(...)
    local h = nat.create(...)
    if h ~= nil then
      local ok, t = pcall(hostsp.create, ...)
      if ok then twins[h] = t end
    end
    return h
  end
  for _, name in ipairs{"setWaypoints", "setLoop"} do
    W[name] = function(h, ...)
      local d = pack(pcall(nat[name], h, ...))
      local t = twins[h]
      if t then pcall(hostsp[name], t, ...) end
      if not d[1] then error(d[2], 0) end
      return unpack(d, 2, d.n)
    end
  end
  W.destroy = function(h, ...)
    local t = twins[h]
    twins[h] = nil
    if t then pcall(hostsp.destroy, t) end
    return nat.destroy(h, ...)
  end
  for _, name in ipairs(SPCMP) do
    local s = stat("sp." .. name)
    W[name] = function(h, ...)
      local t = twins[h]
      if CMP.phase or CMP.twin then return nat[name](h, ...) end
      if not t then s.early = s.early + 1; return nat[name](h, ...) end
      local d = pack(pcall(nat[name], h, ...))
      CMP.phase = "host"
      local hh = pack(pcall(hostsp[name], t, ...))
      CMP.phase = nil
      local cls
      if d[1] ~= hh[1] then cls = "error"
      elseif d[1] then
        for i = 2, max(d.n, hh.n) do cls = worse(cls, classify(d[i], hh[i], 0)) end
      end
      s.calls = s.calls + 1
      if cls == nil then
        s.equal = s.equal + 1
      else
        s[cls] = s[cls] + 1
        local b = CMP.bat[CMP.label]
        if not b then b = {}; CMP.bat[CMP.label] = b end
        b["sp." .. name] = (b["sp." .. name] or 0) + 1
        local key = "sp." .. name
        local ns = CMP.nsamples[key] or 0
        if ns < CAP then
          CMP.nsamples[key] = ns + 1
          local list = CMP.samples[key]
          if not list then list = {}; CMP.samples[key] = list end
          list[ns + 1] = {label = CMP.label, class = cls, args = serlist(pack(...), 1),
                          dev = d[1] and serlist(d, 2) or "error", host = hh[1] and serlist(hh, 2) or "error",
                          draws = "0/0"}
        end
      end
      if not d[1] then error(d[2], 0) end
      return unpack(d, 2, d.n)
    end
  end
  SmoothPath = W
end
local function count_only(label, f)
  local c = CMP.counts
  c[label] = c[label] or 0
  return function(...) c[label] = c[label] + 1; return f(...) end
end
function CMP.wrap_existing()  -- injections made while Tolua loads (Quaternion): counted, not compared
  for _, e in pairs(_INJECT_CPP_FUNC_MAP) do
    if not rawequal(e.tb, Vector3) and e.newFunc ~= nil and rawequal(rawget(e.tb, e.name), e.newFunc) then
      e.tb[e.name] = count_only("quaternion." .. e.name, e.newFunc)
    end
  end
end
function CMP.install_inject()
  local orig = InjectCppMathFunc
  local cache = {GetCachePath = true, SetCachePath = true, ClearCachePath = true}
  local standin = {OddRToBattlePosition = true, BattlePositionToCube = true, BattlePositionToOddR = true}
  InjectCppMathFunc = function(tb, name, new, skip)
    local before = tb[name]
    orig(tb, name, new, skip)
    local after = tb[name]
    if new == nil or rawequal(after, before) or rawequal(tb, Vector3) or cache[name] then return end
    if rawequal(tb, ed.BattleHexgonUtil) then
      CMP.hexorg[name] = before
      if not standin[name] then CMP.hexhost[name] = before end
      tb[name] = CMP.pair("hex." .. name, after, function() return CMP.hexhost[name] end, 1)
    elseif ed.BattleMapMgr and rawequal(tb, ed.BattleMapMgr.class) then
      CMP.maporg[name] = before
      tb[name] = CMP.pair("map." .. name, after, function() return CMP.maphost[name] or before end, 2)
    else
      tb[name] = count_only("other." .. name, after)
    end
  end
end
-- SIM-10 step 5. Each device searcher (ed.AStarPathCpp, made by ed.CreateBattlePathSearch) gets a twin: a Lua
-- ed.AStarPath built from the same config and kept in a weak-key table. InitIgnoreBlockType and InitBasicSkillData go to
-- the twin with the same arguments (the Lua class subtracts the extra radius itself; the native takes it raw: plan,
-- "Extra radius"). Search runs the device first, then the twin, and compares nil against nil and the path cell by cell.
-- ComeBackBattleArea is not mirrored: it draws. The twin must not draw (error if it does). Map calls the twin makes
-- go to the `twin` column of their rows. The twin's own failure is class `error`, not raised.
function CMP.install_astar()
  local C, A = ed.AStarPathCpp, ed.AStarPath
  local twins = setmetatable({}, {__mode = "k"})
  CMP.twins = twins
  local s = stat("astar.Search")
  local create = ed.CreateBattlePathSearch
  ed.CreateBattlePathSearch = function(...)
    local dev = create(...)
    if type(dev) == "table" then twins[dev] = A.New(...) end
    return dev
  end
  for _, name in ipairs{"InitIgnoreBlockType", "InitBasicSkillData"} do
    local orig = C[name]
    C[name] = function(self, ...)
      local t = twins[self]
      if t then t[name](t, ...) end
      return orig(self, ...)
    end
  end
  local release = C.Release
  C.Release = function(self) twins[self] = nil; return release(self) end
  local search = C.Search
  C.Search = function(self, ...)
    local t = twins[self]
    if not t or CMP.phase or CMP.twin then return search(self, ...) end
    local d = pack(pcall(search, self, ...))
    if not d[1] then error(d[2], 0) end  -- the device raised: it raises as it would, no twin
    local real, drawn = ed.rand, 0
    ed.rand = function(...) drawn = drawn + 1; return real(...) end
    CMP.twin = true
    local h = pack(pcall(A.Search, t, ...))
    CMP.twin = nil
    ed.rand = real
    if drawn ~= 0 then error("astar twin drew " .. drawn .. " times from ed.rand", 0) end
    s.calls = s.calls + 1
    local cls
    if not h[1] then cls = "error" else cls = classify(d[2], h[2], 0) end
    if cls == nil then
      s.equal = s.equal + 1
    else
      s[cls] = s[cls] + 1
      local b = CMP.bat[CMP.label]
      if not b then b = {}; CMP.bat[CMP.label] = b end
      b["astar.Search"] = (b["astar.Search"] or 0) + 1
      local ns = CMP.nsamples["astar.Search"] or 0
      if ns < CAP then
        CMP.nsamples["astar.Search"] = ns + 1
        local list = CMP.samples["astar.Search"]
        if not list then list = {}; CMP.samples["astar.Search"] = list end
        list[ns + 1] = {label = CMP.label, class = cls, args = serlist(pack(...), 1),
                        dev = serpath(d[2]), host = h[1] and serpath(h[2]) or "error", draws = "0/0"}
      end
    end
    return unpack(d, 2, d.n)
  end
end
function CMP.hex_ready(src)  -- run host.HEX_NATIVE against a scratch table that falls back to the Lua originals
  local live = ed.BattleHexgonUtil
  local scratch = setmetatable({}, {__index = function(_, name)
    local o = CMP.hexorg[name]
    if o ~= nil then return o end
    return live[name]
  end})
  ed.BattleHexgonUtil = scratch
  local ok, e = pcall(load(src))
  ed.BattleHexgonUtil = live
  if not ok then error(e, 0) end
  for name, f in next, scratch do CMP.hexhost[name] = f end
end
-- SIM-10 step 7c. Run host.MAP_NATIVE's installer against a scratch table that falls back to the Lua originals (maporg),
-- else the live class, and keep every function it set as the host side of the map rows (maphost).
function CMP.map_ready(install)
  local live = ed.BattleMapMgr.class
  local scratch = setmetatable({}, {__index = function(_, name)
    local o = CMP.maporg[name]
    if o ~= nil then return o end
    return live[name]
  end})
  install(scratch)
  for name, f in next, scratch do CMP.maphost[name] = f end
end
"""


def _py(t):
    """A Lua table of strings (a compare sample) as a dict."""
    return {k: v for k, v in t.items()}


def _no_metatable(v):
    """Device mode hands natives' results to Lua as they are; a metatable is not carried across."""
    if isinstance(v, (Userdata, Table)) and v.metatable is not None:
        raise NotImplementedError(f"a native returned {v!r} with a metatable")
    if isinstance(v, Table):
        for x in v.values():
            _no_metatable(x)


# SIM-10. The natives that have a host side in compare mode: a compare row of their own (Vector3Util, the hex and
# map rows, the three SmoothPath rows, A* search) or a mirrored call (SmoothPath create, destroy, setWaypoints, setLoop; the
# A* searcher's create, destroy, initBasicSkillData, setIgnoreBlockType). The map names are the native's for the Lua
# `DoAddBlock`, `DoRemoveBlock` etc. rows. ASSUMED: that pairing is by name; every other `global.name` the game called is
# listed by `Device.no_host_side`.
HOST_SIDE = frozenset(
    [f"Vector3Util.{n}" for n in ("distanceXYZ", "sqrDistanceXYZ", "dotXYZ", "sqrMagnitude", "crossY", "cross")]
    + [f"SmoothPath.{n}" for n in ("create", "destroy", "setWaypoints", "setLoop", "pathLength",
                                   "evaluatePositionXYZByDistance", "evaluateOrientationForwardByDistance")]
    + [f"BattleHexgonUtil.{n}" for n in ("OddRToBattlePosition", "BattlePositionToCube", "BattlePositionToOddR",
                                         "CalcDistByCoordinateOddR", "ConvertCoordinateCubeToOddR",
                                         "ConvertCoordinateOddRToCube", "CalcDistByCoordinateCube", "CalcOddRByCubeOffset",
                                         "CubeRing", "CubeSpiral", "GetCoordinateRangeByOddR", "GetLineHexgons",
                                         "RotationDirToHexgonDir")]
    + [f"BattleAStarPath.{n}" for n in ("create", "destroy", "initBasicSkillData", "setIgnoreBlockType", "search")]
    + [f"BattleMapData.{n}" for n in ("addBlock", "addBlockTrend", "removeBlock", "removeBlockTrend", "getBlockCount",
                                      "getBattleAreaNeighbour", "isMoveBlock", "isOnlyDestructibleBlock",
                                      "isSkillBlockBetweenPositions", "containGroupId", "containMapBlock",
                                      "getNearestEdgePosition", "hasBlockData", "isHexgonPositionHaveEmptyNeighbour",
                                      "isSkillBlock", "onlyGroupId")])


class Device:
    """The six native modules as Lua globals. `unregistered` is the list of (global, field) the Lua read and the
    binary does not register. A `destroy` that arrives while the emulator runs (the game's `__gc` closures, fired by
    Lua's collector inside a callback) is queued and run when the current call returns."""

    def __init__(self, lua, machine):
        self.lua, self.machine = lua, machine
        self.unregistered = []
        self.tables = {}  # global name -> {function name: CFunction}
        self._queue = []
        self._busy = False
        self.closed = False
        self.native_calls = {}  # "global.name" -> calls made through `_run` (the inventory of compare mode, SIM-10)

    @property
    def registered(self):
        return len(self.tables)

    @property
    def library(self):
        return self.machine.image.sha256[:12]

    def close(self):
        """Stop answering the Lua side and let go of the runtime, so its finalisers (the game's `__gc` closures, run when
        the runtime is freed) never reach a machine that is gone. Call it, drop the runtime, collect, then drop the machine."""
        self.closed = True
        self.lua = None
        self.machine.lua = None

    compare = False

    def set_label(self, label):
        """Name the battle the next compared calls belong to (compare mode)."""
        self.lua.globals().CMP.label = label

    def compare_report(self):
        """(stats, per_battle, samples, counts) read from the Lua side of a compare-mode device. stats: key -> dict of
        calls, equal, value, type, nilfalse, draws, error, early; per_battle: label -> key -> mismatches; samples: key ->
        list of dicts; counts: key -> calls of the count-only natives (Quaternion, SmoothPath)."""
        C = self.lua.globals().CMP
        stats = {k: {f: v[f] for f in COMPARE_FIELDS} for k, v in C.st.items()}
        per = {lab: {k: n for k, n in t.items()} for lab, t in C.bat.items()}
        samples = {k: [_py(x) for x in v.values()] for k, v in C.samples.items()}
        counts = {k: v for k, v in C.counts.items()}
        return stats, per, samples, counts

    def no_host_side(self):
        """{global.name: calls} of the natives this device ran that have no host side (compare mode; `HOST_SIDE`)."""
        return {k: n for k, n in sorted(self.native_calls.items()) if k not in HOST_SIDE}

    def install(self):
        lua, m = self.lua, self.machine
        glue = lua.eval(_GLUE)(self._dispatch)
        reads = lambda g, k: self.unregistered.append((g, k))
        found = m.module_tables()
        missing = [g for g in MODULE_CLASSES if g not in found]
        if missing:
            raise NativeError(f"the library registers no table for {missing} (found {sorted(found)})")
        for glob, fields in found.items():
            self.tables[glob] = {k: v for k, v in fields.items() if isinstance(v, CFunction)}
            t = lua.table()
            for k, v in fields.items():
                t[k] = glue(glob, k) if isinstance(v, CFunction) else v
            mt = lua.table()
            mt["__index"] = lua.eval(_INDEX)(reads, glob)
            lua.eval("setmetatable")(t, mt)
            lua.globals()[glob] = t

    def _dispatch(self, mod, name, packed):
        if self.closed:
            return None  # a finaliser during teardown: the glue's `r.fail` errors, which Lua ignores in `__gc`
        lua, m = self.lua, self.machine
        args = [packed[i] for i in range(1, packed.n + 1)]
        if self._busy:
            if name == "destroy":
                self._queue.append((mod, name, args))
                return lua.table_from({"n": 0})
            raise NativeError(f"{mod}.{name} called while the emulator runs a native")
        self._busy = True
        try:
            out = self._run(mod, name, args)
            while self._queue:
                self._run(*self._queue.pop(0))
        finally:
            self._busy = False
        return out

    def _run(self, mod, name, args):
        m, lua = self.machine, self.lua
        self.native_calls[f"{mod}.{name}"] = self.native_calls.get(f"{mod}.{name}", 0) + 1
        try:
            res = m.lua_call(self.tables[mod][name], args)
        except LuaError as e:
            return lua.table_from({"fail": True, "err": e.value, "n": 0})
        for v in res:
            _no_metatable(v)
        out = lua.table()
        for i, v in enumerate(res, 1):
            out[i] = m.to_lua(v)
        out["n"] = len(res)
        return out


def install(lua, machine):
    """Define the six globals on `lua` from `machine`'s binary; returns the `Device`."""
    dev = Device(lua, machine)
    dev.install()
    return dev


_IMAGE = None


def load_device(lua, machine=None, compare=False):
    """Load the battle bundles as the device does: the six globals defined by the binary's own
    `luaopen_*`, `SwitchInjectCppMath` left at its default (on), none of the host's stand-ins. Same order as
    `host.load`: Tolua require, bundles, config prewarm, CLIENT_CALL, AUTO_ULT, miss cache, stub phase.
    Returns the `Device`.

    compare=True: the device still leads, so every value the game sees is the native's, and beside each
    call of a Vector3, hex or map native the host's side is run and compared (COMPARE_*, `Device.compare_report`).
    The host's side is the Lua original, except Vector3 (host.VECTOR3_NATIVE) and the three hex helpers of
    host.HEX_NATIVE (five names, the integer uncached ConvertCoordinateCubeToOddR and CalcDistByCoordinateOddR
    among them)."""
    global _IMAGE
    from gamelab.sim import host
    if sys.platform != "darwin":
        raise NativeError("device mode needs macOS: the natives call Apple's libm, which other platforms round differently")
    if machine is None:
        if _IMAGE is None:
            _IMAGE = Image.load(binary_path("android"))
        machine = Machine(_IMAGE, lua=lua)
    else:
        machine.lua = lua
    if machine.image.format != "elf":
        raise NativeError("device mode reads the natives from the Android libigame.so, not a Mach-O: the IPA's "
                          "UnityFramework is modified (see docs/design.md, 'SIM-10 device natives')")
    dev = install(lua, machine)
    dev.compare = compare
    run_chunk = host.bundle_runner(lua)
    if compare:
        lua.execute(COMPARE_CORE)
        lua.execute("NATIVE_V3 = Vector3Util")
        lua.execute(host.FMA)
        lua.execute(host.VECTOR3_NATIVE)  # the host's Vector3Util, kept as the host side
        lua.execute("HOST_V3 = Vector3Util; CMP.install_v3()")
        lua.execute("NATIVE_SP = SmoothPath")
        lua.execute(host.SMOOTH_NATIVE)  # the host's SmoothPath, kept as the host side
        lua.execute("HOST_SP = SmoothPath; CMP.install_sp()")
    lua.execute("local ok, e = xpcall(require, debug.traceback, 'Tolua.tolua'); "
                "if not ok then MODULE_ERRORS[#MODULE_ERRORS+1] = {'Tolua.tolua', e} end")
    if compare:
        lua.execute("CMP.wrap_existing(); CMP.install_inject()")
    src = host.igame_dir() / "Src"
    for b in host.BUNDLES:
        run_chunk((src / f"{b}.luae").read_bytes(), f"Src/{b}.luae")
        if compare and b == "game_base":  # where the game injects the hex natives, as host.load installs HEX_NATIVE
            lua.eval("CMP.hex_ready")(host.HEX_NATIVE)
        if compare and b == "game_module1":  # the host's map natives, as host.load installs MAP_NATIVE
            lua.eval("CMP.map_ready")(lua.execute(host.MAP_NATIVE))
    lua.execute("for _, n in ipairs(ed.getBattleIndexPrewarnList({})) do ed.ConfigMgr:LoadConfigFile(n) end")
    lua.execute(host.CLIENT_CALL)
    lua.execute(host.AUTO_ULT)
    if compare:
        lua.execute(host.ASTAR_NATIVE)  # the Lua twins' open list, as in host mode; the device's searcher is native
        lua.execute("CMP.install_astar()")
    if lua.globals().HOST_MISS_MODE != "off":
        host.trusted(lua, host.MISS_CACHE)(lua.eval("ed.Unit"), lua.globals().HOST_MISS_MODE)
    lua.keep.stubs.phase = "battle"
    return dev
