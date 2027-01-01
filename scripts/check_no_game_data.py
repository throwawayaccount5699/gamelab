"""Fail when a tracked (or staged) file looks like game data, whatever its name.

    python3 -I scripts/check_no_game_data.py            # every file `git ls-files` lists
    python3 -I scripts/check_no_game_data.py --staged   # files staged for commit (the pre-commit hook)
    python3 -I scripts/check_no_game_data.py PATH...    # only these files
    python3 -I scripts/check_no_game_data.py --commits REV...   # every file of each commit `git rev-list REV...` lists,
                                                                # as committed; no commit at all is exit 2

Checks, per file (docs/data-policy.md):
  1. extension is not on the blocklist (game/binary formats);
  2. size is under MAX_BYTES;
  3. leading bytes do not match a known binary magic (catches a renamed file);
  4. text files hold no long hex/base64 run (an embedded dump);
  5. zip/tar/gzip/bz2/xz files are opened and their members checked the same way (nested up to 3 levels,
     64 MiB expanded budget);
  6. no file or archive member holds a key from WORK/keys/ (GAMELAB_WORK_DIR, else afk-work/ beside the
     repository, also from a worktree inside it), as raw bytes or hex in either case. The keys are read on this machine only and never printed; without that folder (CI) this check is off.
  7. no file or archive member is an order of teams or a model of `tools/learn_net.py`, known by its keys (MADE_FROM_BATTLES).
Exceptions need an entry with a reason in ALLOWED below and a line in docs/data-policy.md.

Prints `<path>: <reason>` per match and exits 1 if any; exits 2 if a file cannot be read or git fails.
Standard library only.
"""
import bz2
import gzip
import io
import json
import lzma
import os
import re
import subprocess
import sys
import tarfile
import zipfile

MAX_BYTES = 1024 * 1024
EXPAND_BUDGET = 64 * 1024 * 1024
MAX_DEPTH = 3

# Exact repository paths allowed despite the checks, each with a reason.
ALLOWED = {}

BLOCKED_EXT = {
    # executables and libraries
    ".exe", ".dll", ".so", ".dylib", ".sys", ".elf", ".xex", ".self", ".nso", ".nro",
    # images, audio, video
    ".dds", ".ktx", ".tga", ".png", ".jpg", ".jpeg", ".bmp", ".webp",
    ".wav", ".ogg", ".mp3", ".wem", ".bnk", ".fsb", ".bk2", ".bik", ".usm", ".mp4", ".webm",
    # archives, packages, disc images, saves
    ".pak", ".rpf", ".vpk", ".pck", ".bundle", ".assets", ".iso", ".xvc", ".nsp", ".xci", ".sav",
    # shaders and generic blobs
    ".dxbc", ".dxil", ".spv", ".cso", ".bin", ".dat", ".dmp",
    # this project: builds, IL2CPP, Lua, Unity, protobuf, traffic
    ".ipa", ".apk", ".xapk", ".apks", ".obb", ".dex", ".so", ".a",
    ".luac", ".bytes", ".unity3d", ".ab", ".ress", ".resource",
    ".pb", ".desc", ".protoset", ".pcap", ".pcapng", ".har",
    # this game's own containers (gamelab/pkg.py, LD-7, LD-11, LD-12): config and script pack, Lua entries,
    # lpak bundles, the downloaded mystical code, key-value stores
    ".jsone", ".luae", ".pkg", ".lpak", ".codee", ".kv",
    # battle stores and model files (OPT-21): derived from game data, live in the work folder
    ".db", ".sqlite", ".sqlite3", ".pkl", ".joblib",
    # neural nets, boosted trees and their arrays (OPT-80): trained on battles, live in the work folder
    ".pt", ".pth", ".ckpt", ".safetensors", ".onnx", ".lgb", ".npy", ".npz",
}

# (magic bytes, offset, label). Extend with your game's own container magics.
MAGICS = [
    (b"MZ", 0, "PE executable"),
    (b"\x7fELF", 0, "ELF executable"),
    (b"\xcf\xfa\xed\xfe", 0, "Mach-O executable"),
    (b"DDS ", 0, "DDS texture"),
    (b"\x89PNG", 0, "PNG image"),
    (b"\xff\xd8\xff", 0, "JPEG image"),
    (b"OggS", 0, "Ogg audio"),
    (b"RIFF", 0, "RIFF (WAV/AVI/WebP)"),
    (b"fLaC", 0, "FLAC audio"),
    (b"ID3", 0, "MP3 audio"),
    (b"BIK", 0, "Bink video"),
    (b"KB2", 0, "Bink 2 video"),
    (b"ftyp", 4, "MP4/MOV video"),
    (b"DXBC", 0, "DXBC shader"),
    (b"\x03\x02\x23\x07", 0, "SPIR-V"),
    (b"glTF", 0, "glTF binary"),
    (b"UnityFS", 0, "Unity bundle"),
    (b"\xc1\x83\x2a\x9e", 0, "Unreal pak/asset"),
    (b"7z\xbc\xaf\x27\x1c", 0, "7-Zip archive (cannot be checked)"),
    (b"Rar!", 0, "RAR archive (cannot be checked)"),
    (b"\x28\xb5\x2f\xfd", 0, "Zstandard (cannot be checked)"),
    (b"\xaf\x1b\xb1\xfa", 0, "IL2CPP global-metadata.dat"),
    (b"\xff\xff\xff\xff", 0, "the game's asset container (igame.pkg entry or .jsone; gamelab/pkg.py MAGIC)"),
    (b"\x1bLua", 0, "Lua bytecode"),
    (b"\x1bLJ", 0, "LuaJIT bytecode"),
    (b"UnityWeb", 0, "Unity web bundle"),
    (b"UnityRaw", 0, "Unity raw bundle"),
    (b"\xca\xfe\xba\xbe", 0, "Mach-O fat binary or Java class"),
    (b"dex\n", 0, "Android DEX"),
    (b"\xd4\xc3\xb2\xa1", 0, "pcap capture"),
    (b"\xa1\xb2\xc3\xd4", 0, "pcap capture"),
    (b"\x0a\x0d\x0d\x0a", 0, "pcapng capture"),
    (b"SQLite format 3\x00", 0, "SQLite database"),
]

# Keys that a JSON file made from stored battles always has (OPT-80, tools/learn_net.py).
MADE_FROM_BATTLES = [
    ({"pool", "size", "scores"}, "an order of teams (tools.learn_net order)"),
    ({"pool", "size", "features", "trees"}, "a model of teams (tools.learn_net train)"),
]

LONG_RUN = re.compile(rb"(?:[0-9A-Fa-f]{2}[\s,]*){512,}|[A-Za-z0-9+/=]{2048,}")


def magic_of(head):
    for magic, off, label in MAGICS:
        if head[off:off + len(magic)] == magic:
            return label
    return None


def looks_binary(data):
    return b"\0" in data[:8192]


def made_from_battles(data):
    try:
        doc = json.loads(data)
    except (ValueError, RecursionError):
        return []
    return [label for keys, label in MADE_FROM_BATTLES if isinstance(doc, dict) and keys <= doc.keys()]


def check_blob(name, data, depth, budget, keys=()):
    """Return a list of reasons for this blob (and its archive members)."""
    reasons = []
    if keys:
        low = data.lower()  # keys are lowercased by secret_keys(): hex in any case matches
        if any(k in low for k in keys):
            reasons.append("contains a key from WORK/keys/ (keys are never committed)")
    label = magic_of(data[:16])
    if label:
        reasons.append(label)
    reasons += made_from_battles(data)
    if depth >= MAX_DEPTH:
        return reasons
    members = None
    try:
        if zipfile.is_zipfile(io.BytesIO(data)):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                members = []
                for info in z.infolist():
                    if info.is_dir():
                        continue
                    budget[0] -= info.file_size
                    if budget[0] < 0:
                        return reasons + ["archive over the expand budget (cannot be checked)"]
                    members.append((info.filename, z.read(info)))
        elif data[:2] == b"\x1f\x8b":
            members = [("<gzip stream>", gzip.decompress(data))]
        elif data[:3] == b"BZh":
            members = [("<bz2 stream>", bz2.decompress(data))]
        elif data[:6] == b"\xfd7zXZ\x00":
            members = [("<xz stream>", lzma.decompress(data))]
        elif len(data) > 262 and data[257:262] == b"ustar":
            with tarfile.open(fileobj=io.BytesIO(data)) as t:
                members = []
                for m in t.getmembers():
                    if not m.isfile():
                        continue
                    budget[0] -= m.size
                    if budget[0] < 0:
                        return reasons + ["archive over the expand budget (cannot be checked)"]
                    members.append((m.name, t.extractfile(m).read()))
    except Exception as e:  # a corrupt archive is itself suspicious
        return reasons + [f"archive that fails to open ({type(e).__name__})"]
    for mname, mdata in members or ():
        ext = os.path.splitext(mname)[1].lower()
        if ext in BLOCKED_EXT:
            reasons.append(f"{ext} file in archive ({mname})")
        for r in check_blob(mname, mdata, depth + 1, budget, keys):
            reasons.append(f"{r} in archive ({mname})")
    return reasons


def main_checkout(root=None):
    """The checkout whose siblings are the game and work folders: the outermost folder at or above this repository
    that holds the `.analysis-root` marker, so a worktree at `.claude/worktrees/<name>` finds the same `afk-work/`
    as its checkout (gamelab.paths.main_checkout; this script stays standard-library only and runs with -I)."""
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    found, d = root, root
    while True:
        parent = os.path.dirname(d)
        if parent == d:
            return found
        d = parent
        if os.path.isfile(os.path.join(d, ".analysis-root")):
            found = d


def secret_keys():
    """The keys in WORK/keys/, each as raw bytes and as hex, lowercased (check_blob compares lowercased data), so no
    committed file can carry one in either case."""
    work = os.environ.get("GAMELAB_WORK_DIR")
    work = os.path.expanduser(work) if work else os.path.join(os.path.dirname(main_checkout()), "afk-work")
    folder = os.path.join(work, "keys")
    keys = []
    try:
        for fn in sorted(os.listdir(folder)):
            with open(os.path.join(folder, fn), "rb") as f:
                k = f.read().strip()
            if len(k) >= 8:  # shorter would match ordinary text by chance
                keys += [k.lower(), k.hex().encode()]
    except OSError:  # no keys folder: nothing to look for
        pass
    return keys


def check_file(path, data, keys=()):
    if path.replace(os.sep, "/") in ALLOWED:
        return []
    reasons = []
    ext = os.path.splitext(path)[1].lower()
    if ext in BLOCKED_EXT:
        reasons.append(f"blocked extension {ext}")
    if len(data) > MAX_BYTES:
        reasons.append(f"over {MAX_BYTES // 1024} KiB ({len(data)} bytes)")
    reasons += check_blob(path, data, 0, [EXPAND_BUDGET], keys)
    if not looks_binary(data) and LONG_RUN.search(data):
        reasons.append("long hex/base64 run (embedded dump?)")
    return reasons


def git_list(args):
    out = subprocess.run(["git", *args], capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p]


def committed_files(revs):
    """(path, bytes) of every file of every commit, each version once; None for what is no file (a submodule)."""
    def git(*args, **kw):
        return subprocess.run(["git", "--no-replace-objects", *args], capture_output=True, check=True, **kw).stdout

    commits = git("rev-list", *revs, "--").decode().split()
    if not commits:
        raise ValueError("no commit to check")
    entries = {}
    for commit in commits:
        for line in git("ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0")[:-1]:
            info, _, name = line.partition(b"\t")
            _, kind, blob = info.split()
            entries[name.decode("utf-8", "surrogateescape"), blob] = kind == b"blob"
    out = io.BytesIO(git("cat-file", "--batch", input=b"".join(blob + b"\n" for (_, blob), ok in entries.items() if ok)))
    for (name, blob), ok in entries.items():
        data = None
        if ok:
            head = out.readline().split()
            if head[:2] != [blob, b"blob"]:
                raise ValueError("git gave another object")
            data = out.read(int(head[2]))
            out.read(1)
        yield name, data


def check_commits(revs):
    bad, code, keys = 0, 0, secret_keys()
    try:
        for name, data in committed_files(revs):
            if data is None:
                print(f"{name}: not a file", file=sys.stderr)
                code = 2
                continue
            for reason in check_file(name, data, keys):
                print(f"{name}: {reason}")
                bad += 1
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        print(f"cannot read the commits: {e}", file=sys.stderr)
        code = 2
    if bad:
        print(f"\n{bad} problem(s) in the commits. See docs/data-policy.md.", file=sys.stderr)
    return 1 if bad else code


def main(argv):
    if argv[:1] == ["--commits"]:
        return check_commits(argv[1:])
    staged = "--staged" in argv
    paths = [a for a in argv if a != "--staged"]
    try:
        if staged:
            names = git_list(["diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"])
        elif not paths:
            names = git_list(["ls-files", "-z"])
        else:
            names = paths
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"cannot list files with git: {e}", file=sys.stderr)
        return 2
    bad, unreadable = 0, 0
    keys = secret_keys()
    for name in names:
        try:
            if staged:  # check what will be committed, not the working copy
                data = subprocess.run(["git", "show", f":{name}"], capture_output=True, check=True).stdout
            else:
                if os.path.islink(name) or not os.path.isfile(name):
                    if paths:
                        print(f"{name}: not a regular file", file=sys.stderr)
                        unreadable += 1
                    continue
                with open(name, "rb") as f:
                    data = f.read()
        except (OSError, subprocess.CalledProcessError) as e:
            print(f"{name}: cannot read ({e})", file=sys.stderr)
            unreadable += 1
            continue
        for reason in check_file(name, data, keys):
            print(f"{name}: {reason}")
            bad += 1
    if bad:
        print(f"\n{bad} problem(s). See docs/data-policy.md. Nothing from the game may be committed.",
              file=sys.stderr)
        return 1
    return 2 if unreadable else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
