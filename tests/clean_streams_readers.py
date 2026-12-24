"""What tests/test_clean_streams_readers_<n>.py run: do the readers of a stream see the same in its cleaned bytes (ENV-9)?

Why parts: the comparison reads every folder of real streams twice.
scripts/pytest_parts.py cuts a file into its classes only above SPLIT_OVER tests, so each part is a file of its own.
`shares` gives every folder to one part, by the bytes of its game streams, which are all that the readers decode;
tests/test_clean_streams.py checks that no folder is left out or read twice.

Messages hold counts only, no value and no folder name."""
import sys
import tempfile
from pathlib import Path

from gamelab import paths
from tools import clean_streams as cs

sys.path.insert(0, str(paths.REPO_ROOT / "scripts"))
import pc  # noqa: E402
import pc_remote  # noqa: E402

PARTS = 4
WORK = paths.main_checkout().parent / paths.WORK_DIR_NAME


def folders():
    """{relative folder: [path]} of the scope's stream files. The game packs are not walked: they are most of the scope's
    files and hold no stream."""
    patterns = [p for p in pc.GATE_INPUTS if not any(part.startswith("igame") for part in p.split("/"))]
    out = {}
    for rel, path in pc_remote.scope_files(WORK.parent, patterns)[0].items() if WORK.is_dir() else ():
        if cs.side(rel):
            out.setdefault(rel.rpartition("/")[0], []).append(path)
    return out


def shares(found):
    """PARTS lists of the folders of `found`, each folder in one: the largest first, to the part with the least."""
    def size(files):
        return sum(len(data) for data in (path.read_bytes() for path in files) if cs._split(data))
    sizes = {rel: size(files) for rel, files in found.items()}
    loads, out = [0] * PARTS, [[] for _ in range(PARTS)]
    for rel in sorted(sizes, key=lambda r: (-sizes[r], r)):
        least = loads.index(min(loads))
        loads[least] += sizes[rel]
        out[least].append(rel)
    return out


class Readers:
    """The test of one part; a class with a number `part` and unittest.TestCase makes it run."""

    def test_readers_see_the_same(self):
        """accounts.segments and lineup.scan_captures: the same rows from the files and from their cleaned bytes.
        Only folders where a game stream changes: the readers skip every other stream at its first header, and on the PC
        nothing changes."""
        found, key = folders(), cs._key(WORK.parent)
        if not found or key is None:
            self.skipTest("needs stream files and keys/request.key in the work folder")
        if not (WORK / "igame" / "Pb" / "igame.pbe").is_file():
            self.skipTest("needs igame/Pb/igame.pbe in the work folder")
        from gamelab.client import hosted
        from tools import accounts, lineup
        pool = hosted.pool_from(WORK / "igame" / "Pb" / "igame.pbe")

        def rows(folder):
            logins, templates, deployed = lineup.scan_captures([folder], pool, key)
            text = lambda row: [x.SerializeToString(deterministic=True) if hasattr(x, "SerializeToString") else x  # noqa: E731
                                for x in (*row[:2], *row[3:])]
            return ([s[1:] for s in accounts.segments(folder, pool, key)], list(map(text, logins)),
                    list(map(text, templates)), deployed)
        differ = compared = 0
        for rel in shares(found)[self.part]:
            cleaned = {path.name: cs.clean(path.read_bytes(), cs.side(path.name), key) for path in found[rel]}
            if not any(values for _, values in cleaned.values()):
                continue
            with tempfile.TemporaryDirectory() as tmp:
                for name, (data, _) in cleaned.items():
                    (Path(tmp) / name).write_bytes(data)
                compared += 1
                differ += rows(found[rel][0].parent) != rows(tmp)
        self.assertEqual(differ, 0, f"of {compared} folders")
