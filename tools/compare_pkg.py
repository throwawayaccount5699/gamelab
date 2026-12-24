"""Compare two decoded script packs by their manifests: which entries are the same, changed, added or removed (LD-12).

    python -m tools.compare_pkg <old>/manifest.json <new>/manifest.json [--names <folder prefix>]

Why: the Android client downloads a hot-updated igame.pkg into its data folder (LD-12), and the catalog, the
server and the simulator were built from the pack shipped in the build. This says how far apart the two are,
counted per top folder (Config, Pb, Src, Tolua, jsone), from the payload sha256 that tools.decode_pkg records.
Entry names stay on the terminal; only counts go into docs (data policy). `--names Src/` prints the names of
changed, added and removed entries under that prefix, for reading them locally.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

KINDS = ("same", "changed", "added", "removed", "unknown")


def load(path):
    """{entry name: payload sha256, or None if the entry failed to decode} from a decode_pkg manifest."""
    with open(path, encoding="utf-8") as f:
        return {e["name"]: e.get("sha256") for e in json.load(f)["entries"]}


def top(name):
    return name.split("/")[0] if "/" in name else "."


def compare(old, new):
    """{name: kind} for every name in either manifest. An entry that failed to decode on either side is
    "unknown", never same, changed, added or removed."""
    out = {}
    for name in sorted(old.keys() | new.keys()):
        if old.get(name, "") is None or new.get(name, "") is None:
            out[name] = "unknown"
        elif name not in new:
            out[name] = "removed"
        elif name not in old:
            out[name] = "added"
        else:
            out[name] = "same" if old[name] == new[name] else "changed"
    return out


def counts(result):
    """{top folder: Counter(kind)}"""
    per = {}
    for name, kind in result.items():
        per.setdefault(top(name), Counter())[kind] += 1
    return per


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("old", help="manifest.json of the reference pack")
    ap.add_argument("new", help="manifest.json of the pack to compare")
    ap.add_argument("--names", metavar="PREFIX", help="print changed/added/removed entry names under this prefix")
    args = ap.parse_args(argv)
    result = compare(load(args.old), load(args.new))
    per = counts(result)
    total = Counter(result.values())
    print(f"{'folder':<10}" + "".join(f"{k:>9}" for k in KINDS))
    for folder in sorted(per):
        print(f"{folder:<10}" + "".join(f"{per[folder][k]:>9}" for k in KINDS))
    print(f"{'all':<10}" + "".join(f"{total[k]:>9}" for k in KINDS))
    if total["unknown"]:
        print(f"warning: {total['unknown']} entries failed to decode on one side or both; counts are incomplete")
    if args.names is not None:
        for name, kind in result.items():
            if kind != "same" and name.startswith(args.names):
                print(f"{kind:<8} {name}")
    return 1 if total["unknown"] else 0


if __name__ == "__main__":
    sys.exit(main())
