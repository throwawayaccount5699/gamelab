"""Build a decoded pack that is pack A with named entries taken from pack B (SIM-11).

    python -m tools.mix_pkg --base PACK --from PACK --entry NAME [--entry NAME ...] --out PACK

Why (SIM-11): a battle record is replayed on the scripts of its own battle-server version. The client compares the
thousands of `ed.battleCheckVersion` with the record's (READ IN CODE, hu_game_common2.lua 264100-264170), and the
v125010 records need the hot-update pack with hero 148's script entry from the base pack (MEASURED: 16 of 16 battles
reproduce; see docs/sim/rules.md). A PACK is a decoded pack folder holding `manifest.json`, as
`tools.decode_pkg` writes it. The output is a full copy, not links: decode_pkg rewrites files in place, so links
would drift with their source. Its `manifest.json` (own pack hash, `tools.lineup.pack_hash`) lists the mixed entries
under `mixed`; it holds no path and no time, so the same inputs give the same bytes. Files the manifest does not list
(the base pack keeps its `jsone` files under other names) are copied too; dotfiles are not. The result lives in the
work folder only (`ensure_outside_repo`). The tool leaves both source packs alone.

shortcut: the mixed pack is a reconstruction. It is confirmed only on the battles that replay on it; entries those
battles do not load may differ from the real server revision. ASSUMED beyond them.
"""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.paths import InsideRepoError, ensure_outside_repo  # noqa: E402


class MixError(Exception):
    pass


def _read_manifest(pack, label):
    path = pack / "manifest.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise MixError(f"--{label}: no readable manifest.json in {pack} ({e.__class__.__name__})")
    if not isinstance(manifest, dict) or not isinstance(manifest.get("entries"), list):
        raise MixError(f"--{label}: manifest.json in {pack} has no entries list")
    return manifest, hashlib.sha256(path.read_bytes()).hexdigest()


def _inside(path, folder):
    return path == folder or folder in path.parents


def build(base, src, entries, out):
    """Build the mixed pack at `out`; returns (total, changed, added, hash). Raises MixError; a failed check writes nothing, a failed copy removes its own .partial (parent folders of --out may remain)."""
    base, src = Path(base).resolve(), Path(src).resolve()
    if not entries:
        raise MixError("no --entry given")
    if base == src:
        raise MixError("--base and --from are the same folder")
    try:
        out = ensure_outside_repo(out)
    except InsideRepoError as e:
        raise MixError(str(e))
    if _inside(out, base) or _inside(out, src):
        raise MixError(f"--out {out} is inside a source pack")
    if out.exists():
        raise MixError(f"--out {out} exists")
    partial = out.with_name(out.name + ".partial")
    if partial.exists():
        raise MixError(f"{partial} exists")
    bm, bhash = _read_manifest(base, "base")
    sm, shash = _read_manifest(src, "from")
    brows = {r["name"]: r for r in bm["entries"]}
    srows = {r["name"]: r for r in sm["entries"]}
    names = sorted(set(entries))
    for name in names:
        row = srows.get(name)
        if row is None:
            raise MixError(f"entry {name} is not in --from's manifest")
        if not (src / name).is_file():
            raise MixError(f"entry {name}: file missing in --from")
        if row.get("sha256") is None:
            raise MixError(f"entry {name}: null sha256 in --from's manifest")
        if name in brows and brows[name].get("sha256") == row["sha256"]:
            raise MixError(f"entry {name} is the same in both packs")
    changed = sum(1 for n in names if n in brows)
    added = len(names) - changed
    rows = [srows[r["name"]] if r["name"] in names else r for r in bm["entries"]]
    rows += [srows[n] for n in names if n not in brows]
    manifest = {
        "build": f"{bm.get('build')}+{sm.get('build')}:{len(names)}",
        "index_unknown_field": bm.get("index_unknown_field"),
        "mixed": {"base": bhash[:16], "from": shash[:16], "entries": names},
        "entries": rows,
    }
    text = json.dumps(manifest, indent=1)
    partial.mkdir(parents=True)  # no exist_ok: a concurrent run's .partial raises here, before the cleanup below
    try:
        for path in sorted(base.rglob("*")):
            rel = path.relative_to(base)
            if not path.is_file() or any(p.startswith(".") for p in rel.parts) or str(rel) == "manifest.json":
                continue
            (partial / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, partial / rel)
        for name in names:
            (partial / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / name, partial / name)
        with open(partial / "manifest.json", "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        partial.rename(out)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return len(rows), changed, added, hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", required=True)
    ap.add_argument("--from", dest="src", required=True)
    ap.add_argument("--entry", action="append", default=[])
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        total, changed, added, h = build(a.base, a.src, a.entry, a.out)
    except MixError as e:
        print(f"mix_pkg: {e}", file=sys.stderr)
        return 1
    print(f"{total} entries, from --from: changed {changed}, added {added}, manifest {h}, {Path(a.out).resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
