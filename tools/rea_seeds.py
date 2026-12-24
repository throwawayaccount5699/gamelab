"""Write a REA Ghidra seed file of the IL2CPP method names, so REA's analysis of UnityFramework comes up named.

    .venv/bin/python -m tools.rea_seeds [--script FILE] [--out ...]

`--script` is by default `WORK/il2cpp/il2cpp_dump/script.json`, where Il2CppDumper's output belongs.

Why: REA 6.8.0 runs Ghidra 12.1.x only (its GhidraReleasePolicy: SUPPORTED_GHIDRA_VERSION 12.1.4, other 12.1
builds "compatible", anything else "unsupported"). The imported analysed project was saved by Ghidra 12.2,
and 12.1.4 refuses it ("created with a newer version of Ghidra", MEASURED 1 run, 2026-12-03). REA 6.8.0 also reads
no project-path setting. What it does read is `REA_GHIDRA_SEED_FILE`: `address<TAB>kind[<TAB>name]` lines that
its pre-analysis script applies before auto-analysis (READ IN CODE: rea-agents 6.8.0 dist/ghidra/
GhidraAnalysisSeeds.js `parseGhidraSeeds`). Its rules, enforced here so REA does not reject the file: the address
is 0x-prefixed hex, the kind is function/code/label, the name has no whitespace and at most 2000 characters, an
(address, kind) pair appears once, at most 1,000,000 entries and 32 MiB.

Input is Il2CppDumper's `script.json` (`ScriptMethod[].Address`, `.Name`). Its addresses are offsets from the
image base, and UnityFramework's `__TEXT` vmaddr is 0 (otool -l, IPA 1.8.21; all three copies in WORK share one
SHA-256), so they are Ghidra addresses as they are. Generic-shared methods share one address: the first name
wins (shortcut: the other names are dropped, as in the imported project). Whitespace inside names (generic
argument lists) is removed.

The output is derived from game data: it goes to the work folder (`WORK/rea/UnityFramework.seeds`), never the repo.
`scripts/rea_mcp.sh` sets REA_GHIDRA_SEED_FILE to it when it exists.
"""
import argparse
import json
import re
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.paths import ensure_outside_repo, work_dir  # noqa: E402

MAX_ENTRIES = 1_000_000
MAX_BYTES = 32 * 1024 * 1024
MAX_NAME = 2000
SCRIPT = Path("il2cpp") / "il2cpp_dump" / "script.json"
OUT = Path("rea") / "UnityFramework.seeds"
SPACE = re.compile(r"[\s\0]+")


def seed_lines(methods):
    """Seed lines for ScriptMethod entries: one function seed per address, first name wins."""
    seen = set()
    for m in methods:
        addr = int(m["Address"])
        name = SPACE.sub("", m.get("Name") or "")[:MAX_NAME]
        if addr in seen:
            continue
        seen.add(addr)
        yield f"0x{addr:x}\tfunction\t{name}" if name else f"0x{addr:x}\tfunction"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--script", type=Path, help=f"Il2CppDumper script.json (default WORK/{SCRIPT})")
    ap.add_argument("--out", type=Path, help=f"seed file to write (default WORK/{OUT})")
    a = ap.parse_args(argv)

    script = a.script or work_dir() / SCRIPT
    out = ensure_outside_repo(a.out or work_dir() / OUT)
    if not script.is_file():
        print(f"no script.json at {script}: run Il2CppDumper into WORK/il2cpp/il2cpp_dump/ or pass --script FILE",
              file=sys.stderr)
        sys.exit(2)
    methods = json.loads(script.read_text(encoding="utf-8"))["ScriptMethod"]
    lines = list(seed_lines(methods))
    text = "# rea-ghidra-seeds-v1 from Il2CppDumper script.json ScriptMethod\n" + "\n".join(lines) + "\n"
    size = len(text.encode("utf-8"))
    if len(lines) > MAX_ENTRIES or size > MAX_BYTES:
        sys.exit(f"{len(lines)} entries, {size} bytes: over REA's limits ({MAX_ENTRIES}, {MAX_BYTES})")
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"{len(lines)} function seeds from {len(methods)} methods ({len(methods) - len(lines)} shared addresses), "
          f"{size / 1048576:.1f} MiB -> {out}")


if __name__ == "__main__":
    main()
