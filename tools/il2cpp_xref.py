"""Which C# methods load a given string literal: string-literal cross-references for an arm64 IL2CPP build.

    xcrun llvm-objdump -d --no-show-raw-insn --section=il2cpp <UnityFramework> > WORK/il2cpp.s   # scratch, ~20M lines
    python -m tools.il2cpp_xref WORK/il2cpp.s <Il2CppDumper dir> "ed.luaStarBattleByIDFunc" ...

Why: Il2CppDumper's `stringliteral.json` gives each literal the address of its metadata-usage slot, and
`script.json` gives every method's start address, but neither says which method uses which literal. IL2CPP arm64
code loads a slot with `adrp xN, page` followed by `ldr`/`add ..., [xN, #off]`, so pairing the two and mapping the
instruction to the method that contains it answers "who calls Lua function X" (LD-1) from static code alone.

shortcut: it tracks only the last `adrp` per register, in file order, and ignores branches, so a page reused across
a branch can give a false hit; treat results as candidates and read the method's code before quoting it.
Prints method names only (no literal values beyond the ones you pass), so the output is safe to quote in docs.
"""
import argparse
import bisect
import json
import re
import sys

ADRP = re.compile(r"^\s*([0-9a-f]+):\s+adrp\s+(x\d+), 0x([0-9a-f]+)")
USE = re.compile(r"^\s*([0-9a-f]+):\s+(?:ldr|add)\s+\w+, \[?(x\d+), #0x([0-9a-f]+)")


def xrefs(asm_lines, slots, methods):
    """asm_lines: llvm-objdump text; slots: {address: label}; methods: [(start, name)]. Returns {label: set(names)}."""
    methods = sorted(methods)
    starts = [a for a, _ in methods]
    page, hits = {}, {}
    for line in asm_lines:
        m = ADRP.match(line)
        if m:
            page[m[2]] = int(m[3], 16)
            continue
        m = USE.match(line)
        if m and m[2] in page:
            target = page[m[2]] + int(m[3], 16)
            if target in slots:
                i = bisect.bisect_right(starts, int(m[1], 16)) - 1
                hits.setdefault(slots[target], set()).add(methods[i][1] if i >= 0 else "?")
    return hits


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("asm", help="llvm-objdump -d output of the il2cpp section")
    ap.add_argument("dump", help="Il2CppDumper output folder (script.json)")
    ap.add_argument("literal", nargs="+", help="exact string literal(s) to trace")
    args = ap.parse_args(argv)
    with open(f"{args.dump}/script.json", encoding="utf-8") as f:
        script = json.load(f)
    wanted = set(args.literal)
    slots = {s["Address"]: s["Value"] for s in script["ScriptString"] if s["Value"] in wanted}
    for missing in sorted(wanted - set(slots.values())):
        print(f"not a literal in script.json: {missing!r}", file=sys.stderr)
    methods = [(m["Address"], m["Name"]) for m in script["ScriptMethod"]]
    with open(args.asm, encoding="utf-8") as f:
        hits = xrefs(f, slots, methods)
    for lit in args.literal:
        print(f"{lit!r}: {', '.join(sorted(hits.get(lit, ()))) or 'no reference found'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
