"""Prove that a second machine holds everything of the first, and pack only what is missing (the move to a new computer).

Why: a copy of many folders ends without an error and still lacks files, and a look at sizes and times does not show it.
Here each machine writes down what it holds, and the two lists are compared.

    python3 move_manifest.py make ROOT... -o FILE [--exclude PATTERN]...
    python3 move_manifest.py compare FIRST SECOND [--list FILE]
    python3 move_manifest.py delta FIRST SECOND --tar OUT

`make` writes for each file its path (from the name of its ROOT on), size and SHA-256, and for a symlink its target. An
SQLite file counts by its content, without the counters that the backup API changes and the unused pages; a -wal or
-journal that SQLite can use is applied in a copy in the temporary folder (TMPDIR), any other is an ordinary file. For a
git repository it writes the refs, the name of every object and which commits something keeps, and runs `git fsck`; what
else is in `.git`, such as hooks, notes or `lfs`, counts as files, and settings by key without their values. What is
rebuilt or is no data is skipped and counted by name (SKIP below, and each --exclude, which matches a name or a whole
path such as `data/logs`). A file that cannot be read, or that changes meanwhile, is named, and no manifest is written.
`compare` prints counts for each ROOT and names each repository that loses something, is damaged or incomplete, or needs
something outside the roots. Every object of FIRST must be in SECOND; and what a ref, a stash or the HEAD of a checkout
of FIRST points to must be kept there by a ref, a stash or a checkout, because git deletes the rest later. A path is the
same in both Unicode forms.
`delta`, on the first machine, packs what is only in FIRST at its place. What differs, or stands where SECOND has
something else, a name in other letters (case, Unicode form) or a database, goes under `mac-delta/`. Unpack it on the
second machine in the folder that holds the roots, before anything else changes there. Git objects are not in the tar.
Not compared: empty folders, file modes and times. Known limits:
- `git status` may run the clean filters that a repository has set up;
- in a folder that is a bare repository and also has a `.git`, that `.git` is not read;
- on a disk that ignores case, two missing names that differ only in case unpack onto each other;
- content that is only staged or only in the reflog must be in SECOND, but nothing checks that git's cleanup spares it;
- a worktree in SECOND that still points to the first machine hides a loss while a disk of that machine is attached:
  run `make` for SECOND without such a disk;
- repair worktrees in SECOND with `git worktree repair`, not by hand;
- a damaged repository in `.git/modules` stops `make`: repair or remove it;
- in a -wal that is damaged in the middle, what follows the damage is not reported;
- files of FIRST can land in the folder of a bare repository of SECOND, over nothing: look for `*.lock` there.

Exit codes: 0 done, and for `compare` nothing of FIRST is missing or differs; 1 something is or does; 2 bad input or an
unreadable file. The manifest, the list and the tar hold private paths: mode 0600, and never inside a git repository.
One file, standard library only, Python 3.9 or later: copy it to the second machine and run it there.
"""
import argparse
import collections
import concurrent.futures
import contextlib
import fnmatch
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unicodedata
import urllib.parse

FORMAT = "move-manifest-3"
SKIP = (".git", ".venv", "__pycache__", ".pytest_cache", "node_modules", ".DS_Store", "._*")
WORKERS = 4  # MEASURED (one run each, 45,000 made-up files in the disk cache, 10 processors): 1, 8 and 16 are slower
BATCH = 64  # files per piece of work
CHUNK = 1 << 20
GIT_READ = ("config", "config.worktree", "hooks", "info")  # named one by one when they differ
GIT_OWN = ("HEAD", "objects", "refs", "logs", "index", "packed-refs", "description", "branches", "worktrees", "modules",
           "shallow", "reftable", "rr-cache", "FETCH_HEAD", "ORIG_HEAD", "COMMIT_EDITMSG", "AUTO_MERGE", "gc.log",
           "gc.pid")  # refs and objects cover these; anything else is a file like others
LINKED_OWN = ("commondir", "gitdir", "locked")  # of a linked worktree, besides GIT_OWN
CLONE_SETS = {f"core.{key}" for key in ("repositoryformatversion", "filemode", "bare", "logallrefupdates", "ignorecase",
                                        "precomposeunicode", "symlinks")}
# The lines of git's errors that name an object, a ref or a folder, and so cannot repeat the value of a setting.
SAFE = re.compile(r"(?:error: |fatal: )?(?:(?:missing|broken link from|to|error in) +\w+ [0-9a-f]{40}.*"
                  r"|[0-9a-f]{40,64}: .*|(?:refs/\S+|HEAD): .*|bad object .*|Could not read .*|Failed to traverse .*"
                  r"|not a git repository.*|gitfile does not point to .*|detected dubious ownership .*|inflate: .*)")
MAGIC = b"SQLite format 3\0"
SIDES = ("-wal", "-journal", "-shm")  # the first two can hold data that the database file lacks
# Header fields that a copy by the backup API does not share: journal mode, change counters, schema counter, version.
OWN = ((18, 20), (24, 28), (40, 44), (92, 100))
LOCK_BYTE = 1 << 30  # the page that holds this byte is never used


class Bad(Exception):
    """Bad input or an unreadable file: exit 2."""


def show(path):
    """A path on one line, whatever its name holds."""
    return json.dumps(path, ensure_ascii=False).encode("utf-8", "backslashreplace").decode()


def nfc(path):
    return unicodedata.normalize("NFC", path)


def fold(path):
    """The same for names that differ only in case or Unicode form."""
    return nfc(nfc(path).casefold())


def top(path):
    return path.split("/", 1)[0]


# --- what is written ---

def is_bare(folder):
    return (os.path.isfile(os.path.join(folder, "HEAD")) and os.path.isdir(os.path.join(folder, "objects"))
            and os.path.isdir(os.path.join(folder, "refs")))


def check_output(path):
    """Refuse a place inside a git repository, or one that does not exist, before the long work."""
    folder = os.path.dirname(os.path.realpath(path))
    if not os.path.isdir(folder) or os.path.isdir(path):
        raise Bad(f"cannot write {show(path)}: no such folder, or it is a folder itself")
    while True:
        if os.path.lexists(os.path.join(folder, ".git")) or is_bare(folder):
            raise Bad(f"{show(path)} is inside a git repository; it holds private paths, so write it elsewhere")
        if folder == os.path.dirname(folder):
            return
        folder = os.path.dirname(folder)


@contextlib.contextmanager
def private(path):
    """A new file of mode 0600 that takes its name only when it is complete."""
    path = os.path.realpath(path)
    fd, temporary = tempfile.mkstemp(prefix=".move-manifest-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as f:
            yield f
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


# --- make ---

class Walk:
    """Every entry under the roots: files to read, links, and what is skipped as [path, reason]."""

    def __init__(self, exclude):
        self.exclude = exclude
        self.files = []  # (path, rel, [ending of a side file that may belong to this database]; None for settings)
        self.links, self.skipped, self.errors = [], [], []
        self.own = {}  # the paths of GIT_READ, as keys
        self.modules = set()  # the repositories of submodules
        self.repos = {}  # {rel: path} of checkouts, bare repositories and those of submodules

    def reason(self, name, rel):
        for pattern in SKIP:
            if fnmatch.fnmatchcase(name, pattern):
                return pattern
        for pattern in self.exclude:
            if fnmatch.fnmatchcase(name, pattern) or fnmatch.fnmatchcase(rel, pattern):
                return pattern
        if name.endswith(".sample") and os.path.dirname(rel) in self.own:
            return "sample hook"
        if name == "refs" and os.path.dirname(rel) in self.own:
            return "info/refs"  # git makes it from the refs
        return None

    def folder(self, path, rel):
        stack = [(path, rel)]
        while stack:
            path, rel = stack.pop()
            if is_bare(path):
                self.git_dir(path, rel, stack, GIT_OWN, bare=True)
                continue
            names = {e.name: e for e in self.scan(path, rel)}
            if ".git" in names:
                self.repos[rel] = path
                if names[".git"].is_dir(follow_symlinks=False) and is_bare(names[".git"].path):
                    self.git_dir(names[".git"].path, f"{rel}/.git", stack, GIT_OWN)
            sides = self.sides(names)
            for e in names.values():
                self.entry(e, f"{rel}/{e.name}", stack, sides)

    def scan(self, path, rel):
        try:
            with os.scandir(path) as found:
                return sorted(found, key=lambda e: e.name)
        except OSError as e:
            self.errors.append((rel, e.strerror))
            return []

    def git_dir(self, path, rel, stack, own, bare=False):
        """The folder of a repository or of a linked worktree: what is not git's own, and the submodules in it."""
        if own is GIT_OWN and not rel.endswith("/.git"):
            self.repos[rel] = path
        names = {e.name: e for e in self.scan(path, rel)}
        sides = self.sides(names)
        for e in names.values():
            name = f"{rel}/{e.name}"
            if e.name in own:
                if bare:
                    self.skipped.append([name, "part of a bare repository"])
            else:
                if e.name in GIT_READ:
                    self.own[name] = True
                self.entry(e, name, stack, sides)
            if e.name == "modules" and e.is_dir(follow_symlinks=False):
                self.find_modules(e.path, name, stack)
            elif e.name == "worktrees" and own is GIT_OWN and e.is_dir(follow_symlinks=False):
                for linked in self.scan(e.path, name):
                    if linked.is_dir(follow_symlinks=False):
                        self.git_dir(linked.path, f"{name}/{linked.name}", stack, GIT_OWN + LINKED_OWN)

    def find_modules(self, path, rel, stack):
        for e in self.scan(path, rel):
            name = f"{rel}/{e.name}"
            if not e.is_dir(follow_symlinks=False):
                continue
            if is_bare(e.path):
                self.modules.add(name)
                self.git_dir(e.path, name, stack, GIT_OWN)
            elif sum(os.path.lexists(os.path.join(e.path, part)) for part in ("HEAD", "config", "objects", "refs")) > 1:
                self.errors.append((name, "a damaged repository of a submodule, which git cannot read"))
            else:  # the name of a submodule can have folders
                self.find_modules(e.path, name, stack)

    @staticmethod
    def sides(names):
        """{name of a database: [ending of a side file]}, for regular files only."""
        found = collections.defaultdict(list)
        for name, e in names.items():
            for end in SIDES:
                owner = names.get(name[:-len(end)]) if name.endswith(end) and e.is_file(follow_symlinks=False) else None
                if owner and owner.is_file(follow_symlinks=False):
                    with contextlib.suppress(OSError):
                        if starts_like_a_database(owner.path):
                            found[owner.name].append(end)
        return found

    def entry(self, e, rel, stack, sides):
        why = self.reason(e.name, rel)
        try:
            if why:
                self.skipped.append([rel, why])
            elif any(e.name.endswith(end) and end in sides.get(e.name[:-len(end)], ()) for end in SIDES):
                base = e.name.rpartition("-")[0]  # it is read with its database, or left out with it
                why = self.reason(base, f"{os.path.dirname(rel)}/{base}")
                if why:
                    self.skipped.append([rel, why])
            elif e.is_symlink():
                self.links.append([rel, "link", 0, os.readlink(e.path)])
            elif e.is_dir(follow_symlinks=False):
                stack.append((e.path, rel))
            elif e.is_file(follow_symlinks=False):
                settings = rel in self.own and e.name in GIT_READ[:2]
                self.files.append((e.path, rel, None if settings else sides.get(e.name, [])))
            else:
                self.skipped.append([rel, "socket, pipe or device"])
        except OSError as error:
            self.errors.append((rel, error.strerror))


def starts_like_a_database(path):
    with open(path, "rb", buffering=0) as f:
        return f.read(len(MAGIC)) == MAGIC


def state(path):
    """Size and time of change; None when there is no such file."""
    try:
        s = os.stat(path)
    except FileNotFoundError:
        return None
    return s.st_size, s.st_mtime_ns


@contextlib.contextmanager
def complete(path, ends):
    """(a file that holds all of a database, the side files in it): itself, or a copy to which SQLite applied them."""
    ends = [end for end in ends if end != "-shm" and os.path.getsize(path + end)]
    if not ends:
        yield path, []
        return
    with tempfile.TemporaryDirectory(prefix="move-manifest-") as folder:
        copy = os.path.join(folder, "db")
        for end in ("", *ends):
            shutil.copyfile(path + end, copy + end)
        with contextlib.closing(sqlite3.connect(copy)) as db:
            db.execute("SELECT count(*) FROM sqlite_master").fetchall()  # rolls a cut-off transaction back
            _, frames, done = db.execute("PRAGMA wal_checkpoint").fetchone()
            if frames != done:
                raise sqlite3.OperationalError("its -wal cannot be applied")
        if frames > 0:
            yield copy, ["-wal"]
        else:  # SQLite removes a -journal that is none as well: it was one only if the database changed
            yield copy, ["-journal"] if "-journal" in ends and pages_or_none(path) != pages_or_none(copy) else []


def pages_or_none(path):
    with contextlib.suppress(ValueError):
        return digest_database(path)


def number(data, at):
    return int.from_bytes(data[at:at + 4], "big")


def unused_pages(f, size, pages, header):
    """The pages without content: what stands in them is chance, and a backup copy can hold something else there."""
    unused = {LOCK_BYTE // size + 1}
    trunk, seen = number(header, 32), set()
    while trunk:
        if trunk in seen or trunk > pages:
            raise ValueError("no sound list of unused pages")
        seen.add(trunk)
        f.seek((trunk - 1) * size)
        data = f.read(size)
        n = number(data, 4)
        if 8 + 4 * n > size:
            raise ValueError("no sound list of unused pages")
        unused.update(number(data, 8 + 4 * i) for i in range(n))
        trunk = number(data, 0)
    return unused


def digest_database(path):
    """(kind, size, digest) of the content of a database without side files; ValueError when it has not that form."""
    with open(path, "rb") as f:
        header = f.read(100)
        size = int.from_bytes(header[16:18], "big")
        size = 65536 if size == 1 else size
        length = os.fstat(f.fileno()).st_size
        if len(header) < 100 or size < 512 or size & (size - 1):
            raise ValueError("no database header")
        pages = number(header, 28)
        if header[24:28] != header[92:96] or not 0 < pages * size <= length:  # the rule of SQLite itself
            pages, rest = divmod(length, size)
            if rest:
                raise ValueError("not whole pages")
        if length > pages * size:
            raise ValueError("bytes after the last page")
        unused = unused_pages(f, size, pages, header)
        sha, step = hashlib.sha256(), max(1, CHUNK // size)
        f.seek(0)
        for first in range(1, pages + 1, step):
            n = min(step, pages + 1 - first)
            data = bytearray(f.read(n * size))
            if len(data) != n * size:
                raise OSError("it is shorter than before")
            if first == 1:
                for a, b in OWN:
                    data[a:b] = bytes(b - a)
            for page in unused.intersection(range(first, first + n)):
                data[(page - first) * size:(page - first + 1) * size] = bytes(size)
            sha.update(data)
    return "sqlite", pages * size, sha.hexdigest()


def digest_plain(path):
    sha, size = hashlib.sha256(), 0
    with open(path, "rb", buffering=0) as f:
        while True:
            data = f.read(CHUNK)
            if not data:
                return "file", size, sha.hexdigest()
            sha.update(data)
            size += len(data)


def digest(path, ends):
    """({ending: (kind, size, digest)} of a file and of the side files that are no part of it, [the other ones]);
    None when something changed meanwhile."""
    settings, ends = ends is None, ends or []
    before = [state(path + end) for end in ("", *ends)]
    keys = read_settings(path) if settings else None
    if keys is not None:
        return ({"": ("settings", before[0][0], keys)}, []) if state(path) == before[0] else None
    found, used = {}, []
    if starts_like_a_database(path):
        try:
            with complete(path, ends) as (whole, used):
                found[""] = digest_database(whole)
        except (ValueError, sqlite3.DatabaseError) as e:  # damaged, or it only begins like one: its bytes count
            if isinstance(e, sqlite3.OperationalError):
                raise
            used = []
    used = [end for end in ends if end in used or end == "-shm" or not os.path.getsize(path + end)]
    for end in ("", *ends):
        if end not in found and end not in used:
            found[end] = digest_plain(path + end)
    return (found, used) if [state(path + end) for end in ("", *ends)] == before else None


def read_batch(batch):
    """([manifest row], [skipped], [(path, error)]) of some files; one that changes meanwhile gets a second try."""
    rows, skipped, errors = [], [], []
    for path, rel, ends in batch:
        try:
            read = digest(path, ends) or digest(path, ends)
            if read:
                rows += [[rel + end, *found] for end, found in read[0].items()]
                skipped += [[rel + end, "side file of a database"] for end in read[1]]
            else:
                errors.append((rel, "it changes while it is read"))
        except (OSError, sqlite3.Error) as e:
            errors.append((rel, getattr(e, "strerror", None) or str(e)))
    return rows, skipped, errors


class GitError(Exception):
    """git cannot read a repository."""


def git(folder, *args, ok=(0,)):
    """What git prints. It changes nothing: no refresh of the index, no monitor, no fetch of what a partial clone lacks;
    and it reads this repository only, not one in a folder above."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", LC_ALL="C",
               GIT_ALLOW_PROTOCOL="",  # the same for a git before 2.44, which does not know GIT_NO_LAZY_FETCH
               GIT_CEILING_DIRECTORIES=os.path.dirname(os.path.realpath(folder)))
    if is_bare(folder):  # the settings of a submodule can name a checkout that is gone
        env.update(GIT_DIR=folder, GIT_WORK_TREE=folder)
    try:
        p = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.commitGraph=false", "-C", folder, *args],
                           env=env, capture_output=True)
    except FileNotFoundError:
        raise Bad("git is not installed, and the folders hold repositories") from None
    if p.returncode not in ok:
        said = [line.strip() for line in os.fsdecode(p.stderr + p.stdout).split("\n") if SAFE.fullmatch(line.strip())]
        settings = next((f for f in (os.path.join(folder, ".git", "config"), os.path.join(folder, "config"))
                         if os.path.isfile(f)), os.path.join(folder, ".git"))
        raise GitError("; ".join(said[:3])[:300] + (f" and {len(said) - 3} more lines" if len(said) > 3 else "")
                       or f"`git {args[0]}` fails; its settings are in {show(settings)}")
    return os.fsdecode(p.stdout)


def read_settings(path):
    """{key: digest of its values}, without what a clone sets by itself; None when git cannot read the file. A part of a
    key that holds an address, and so perhaps a login, becomes `*`."""
    try:
        lines = git("/", "config", "--file", path, "--no-includes", "--list", "-z").split("\0")[:-1]
    except GitError:
        return None
    found = collections.defaultdict(hashlib.sha256)
    for line in lines:
        key = line.split("\n", 1)[0]
        section, _, rest = key.partition(".")
        middle, _, last = rest.rpartition(".")
        if key not in CLONE_SETS:
            shown = f"{section}.*.{last}" if "@" in middle or "://" in middle else key
            found[shown].update(os.fsencode(line) + b"\0")
    return {key: sha.hexdigest() for key, sha in found.items()}


def read_checkout(folder):
    """The part of an entry that belongs to one checkout, and `common`, the folder of its repository."""
    entry = {"uncommitted": 0, "unpushed": 0, "head": ""}
    try:
        entry["common"] = os.path.realpath(
            os.path.join(folder, git(folder, "rev-parse", "--git-common-dir").removesuffix("\n")))
        head = entry["head"] = git(folder, "rev-parse", "-q", "--verify", "HEAD", ok=(0, 1)).strip()
        if head:
            entry["unpushed"] = int(git(folder, "rev-list", "--count", head, "--not", "--remotes"))
        if not is_bare(folder) and git(folder, "rev-parse", "--is-inside-work-tree").strip() == "true":
            entry["uncommitted"] = git(folder, "status", "--porcelain").count("\n")
    except GitError as e:
        entry["problem"] = str(e)
    return entry


def outside(common, inside):
    """The repository itself and its worktrees, as far as they exist and no root holds them."""
    places = [os.path.dirname(common) if os.path.basename(common) == ".git" else common]
    linked = os.path.join(common, "worktrees")
    for name in os.listdir(linked) if os.path.isdir(linked) else ():
        own = os.path.join(linked, name)
        with contextlib.suppress(FileNotFoundError, NotADirectoryError), open(os.path.join(own, "gitdir"), "rb") as f:
            place = os.path.dirname(os.path.join(own, os.fsdecode(f.read()).removesuffix("\n")))
            if os.path.isdir(place) or os.path.exists(os.path.join(own, "locked")):
                places.append(place)
    return [place for place in places if os.path.realpath(place) not in inside]


def borrowed(common, stores):
    """The object folders that a repository uses besides its own, as far as they are of no repository in the roots."""
    objects = os.path.join(common, "objects")
    try:
        with open(os.path.join(objects, "info", "alternates"), "rb") as f:
            lines = os.fsdecode(f.read()).split("\n")
    except (FileNotFoundError, NotADirectoryError):
        return []
    places = [os.path.realpath(os.path.join(objects, line)) for line in lines if line and not line.startswith("#")]
    return [place for place in places if place not in {os.path.join(store, "objects") for store in stores}]


def read_store(folder, common, inside, stores, heads):
    """The part that all worktrees of a repository share: every object, and the commits that git will keep, which are
    those that a ref, a listed stash or the HEAD of a checkout in the roots reaches."""
    entry = {"refs": {}, "stashes": [], "objects": [], "kept": [], "outside": outside(common, inside)}
    far = borrowed(common, stores)
    problems = [f"borrows objects from outside the roots: {', '.join(map(show, far))}"] if far else []
    try:
        for line in git(folder, "for-each-ref", "--format=%(objectname) %(refname)").split("\n")[:-1]:
            name, ref = line.split(" ", 1)
            entry["refs"][ref] = name
        entry["objects"] = git(folder, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)",
                               "--unordered").split()
        if "refs/stash" in entry["refs"]:
            entry["stashes"] = git(folder, "stash", "list", "--format=%H").split()
        # Not --all: that takes the HEAD of worktrees that are gone, too.
        entry["kept"] = git(folder, "rev-list", "--glob=refs/*", *entry["stashes"], *heads).split()
        entry["unpushed"] = int(git(folder, "rev-list", "--count", "--all", "--not", "--remotes"))
    except GitError as e:
        problems.append(str(e))
    try:
        if git(folder, "config", "--get-regexp", r"^(remote\..*\.promisor|extensions\.partialclone)$", ok=(0, 1)):
            problems.append("a partial clone, so objects may be missing")
        git(folder, "fsck", "--full", "--no-dangling", "--no-progress")
    except GitError as e:
        problems.append(str(e))
    return entry, problems


def read_repos(repos, pool):
    """{path: entry}. One entry of each repository holds refs and objects; its other checkouts name it in `of`."""
    order = sorted(repos, key=lambda rel: (not is_bare(repos[rel]), os.path.isfile(f"{repos[rel]}/.git"), rel))
    found = dict(zip(order, pool.map(read_checkout, [repos[rel] for rel in order])))
    owners, heads = {}, collections.defaultdict(set)
    for rel in order:
        common = found[rel].pop("common", None)
        if common and owners.setdefault(common, rel) != rel:
            found[rel]["of"] = owners[common]
        if common and found[rel]["head"]:
            heads[common].add(found[rel]["head"])
    inside = {os.path.realpath(path) for path in repos.values()}
    stores = pool.map(lambda common: read_store(repos[owners[common]], common, inside, owners, heads[common]),
                      owners)
    for rel, (store, problems) in zip(owners.values(), stores):
        found[rel].update(store)
        if problems:
            problems = [found[rel]["problem"], *problems] if "problem" in found[rel] else problems
            found[rel]["problem"] = "; ".join(dict.fromkeys(problems))
    return found


def cut(items):
    return [items[i:i + BATCH] for i in range(0, len(items), BATCH)]


def counts(skipped):
    """`2 ._*, 1 .venv`: what is not in the manifest."""
    found = collections.Counter(why for _, why in skipped)
    return ", ".join(f"{n:,} {why}" for why, n in sorted(found.items())) or "nothing"


def make(roots, out, exclude):
    check_output(out)
    places = {}
    for root in roots:
        path = os.path.abspath(root)
        name = os.path.basename(path)
        if not os.path.isdir(path) or not name:
            raise Bad(f"{show(root)} is no folder with a name")
        if nfc(name) in map(nfc, places):
            raise Bad(f"two roots are named {show(name)}")
        places[name] = path
    begin = time.monotonic()
    walk = Walk(exclude)
    for name, path in places.items():
        walk.folder(path, name)
    rows, errors = list(walk.links), walk.errors
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        for some, sides, wrong in pool.map(read_batch, cut(walk.files)):
            rows += some
            walk.skipped += sides
            errors += wrong
        repos = {} if errors else read_repos(walk.repos, pool)
        errors += [(rel, repos[rel]["problem"]) for rel in sorted(walk.modules & repos.keys())
                   if not {"objects", "of"} & repos[rel].keys()]
    if errors:
        raise Bad("\n".join([f"{len(errors)} not readable, so no manifest is written:"]
                            + [f"  {show(rel)}: {why}" for rel, why in errors]))
    manifest = {"format": FORMAT, "roots": places, "entries": sorted(rows), "skipped": walk.skipped,
                "own": list(walk.own), "repos": repos}
    with private(out) as f:
        f.write(json.dumps(manifest, separators=(",", ":")).encode())
    seconds = max(time.monotonic() - begin, 1e-6)
    size = sum(row[2] for row in rows)
    print(f"{len(walk.files):,} files, {len(walk.links):,} links, {size / 1e6:,.1f} MB "
          f"in {seconds:.1f} s ({size / 1e6 / seconds:,.0f} MB/s, {len(walk.files) / seconds:,.0f} files/s)")
    print(f"skipped by name: {counts(walk.skipped)}")
    print(f"{len(repos):,} repositories and worktrees")
    for path, repo in sorted(repos.items()):
        if "problem" in repo:
            print(f"  {show(path)}: {repo['problem']}")
        if repo["uncommitted"] or repo["unpushed"]:
            print(f"  {show(path)}: {repo['uncommitted']} uncommitted, {repo['unpushed']} unpushed")
    return 0


# --- compare ---

def load(path):
    try:
        with open(path, "rb") as f:
            manifest = json.load(f)
    except (OSError, ValueError) as e:
        raise Bad(f"cannot read the manifest {show(path)}: {e}") from None
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise Bad(f"{show(path)} is no manifest of this version ({FORMAT})")
    return manifest


def same(one, two):
    if one[1] != two[1]:
        return False
    if one[1] == "settings":
        return not lost_settings(one, two)
    return nfc(one[3]) == nfc(two[3]) if one[1] == "link" else one[3] == two[3]


def lost_settings(one, two):
    """The keys whose values SECOND lacks; one that only SECOND has is no loss."""
    return sorted(key for key, values in one[3].items() if two[3].get(key) != values)


def split(first, second):
    """{"equal", "only in FIRST", "only in SECOND", "differs": [entry]}."""
    there = collections.defaultdict(list)  # Linux can hold both Unicode forms of one name
    for entry in second["entries"]:
        there[nfc(entry[0])].append(entry)
    found = {"equal": [], "only in FIRST": [], "only in SECOND": [], "differs": []}
    here = set()
    for entry in first["entries"]:
        key = nfc(entry[0])
        here.add(key)
        others = there.get(key, ())
        kind = "only in FIRST" if not others else "equal" if any(same(entry, o) for o in others) else "differs"
        found[kind].append(entry)
    found["only in SECOND"] = [e for key, entries in there.items() if key not in here for e in entries]
    return found


def above(path):
    """The folders that hold a path, from its root on."""
    parts = path.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts))]


def inside(path, places):
    return any(place in places for place in [path, *above(path)])


def roots_missing(first, second):
    there = set(map(nfc, second["roots"]))
    return [name for name in first["roots"] if nfc(name) not in there]


def compare_repos(first, second):
    """([(path, what is lost, [ref or object])], number of refs that point to something else in SECOND)."""
    lost, elsewhere = [], 0
    there = {nfc(path): repo for path, repo in second["repos"].items()}
    for side, manifest in (("FIRST", first), ("SECOND", second)):
        lost += [(path, f"in {side}: {repo['problem']}", []) for path, repo in manifest["repos"].items()
                 if "problem" in repo]
    for path, repo in first["repos"].items():
        if "objects" not in repo:
            continue
        if repo["outside"]:
            lost.append((path, f"outside the roots: {', '.join(map(show, repo['outside']))}", []))
        refs, objects, kept = {}, set(), set()
        mine = [path, *(p for p, r in first["repos"].items() if r.get("of") == path)]
        for place in mine:  # what SECOND has where FIRST has this repository or a checkout of it
            store = there.get(nfc(place), {})
            store = there.get(nfc(store.get("of", "")), store)
            refs.update((nfc(ref), name) for ref, name in store.get("refs", {}).items())
            objects.update(store.get("objects", ()))
            kept.update(store.get("kept", ()), store.get("refs", {}).values())
        marks = dict(repo["refs"])
        marks.update((f"stash@{{{i}}}", name) for i, name in enumerate(repo["stashes"]) if i)  # the first is refs/stash
        for place in mine:
            head = first["repos"][place]["head"]
            if head and head not in repo["refs"].values():
                marks[f"HEAD of {place}"] = head
        names = [ref for ref in repo["refs"] if nfc(ref) not in refs]
        loose = [mark for mark, name in marks.items() if name not in kept]
        elsewhere += sum(refs.get(nfc(ref), name) != name for ref, name in repo["refs"].items() if name in kept)
        gone = [name for name in repo["objects"] if name not in objects]
        if names or loose or gone:
            named = sorted({*names, *loose})
            lost.append((path, f"{len(names)} refs only in FIRST, {len(loose)} that nothing in SECOND keeps, "
                         f"{len(gone)} objects only in FIRST" + (": " if named else "")
                         + ", ".join(show(mark)[1:-1] for mark in named[:5])
                         + (f" and {len(named) - 5} more" if len(named) > 5 else ""),
                         [f"ref\t{show(f'{path} {mark}')}" for mark in named]
                         + [f"object\t{show(f'{path} {name}')}" for name in gone]))
    return sorted(lost), elsewhere


def compare(first_path, second_path, list_path):
    if list_path:
        check_output(list_path)
    first, second = load(first_path), load(second_path)
    found = split(first, second)
    table = collections.defaultdict(collections.Counter)
    for name in [*first["roots"], *second["roots"]]:
        table[nfc(name)] = collections.Counter()
    for kind, entries in found.items():
        for entry in entries:
            table[nfc(top(entry[0]))][kind] += 1
    width = max(map(len, table))
    print(f"{'folder':{width}} {'equal':>10} {'only FIRST':>11} {'only SECOND':>12} {'differ':>8}")
    for name, n in table.items():
        print(f"{name:{width}} {n['equal']:>10} {n['only in FIRST']:>11} {n['only in SECOND']:>12} {n['differs']:>8}")
    for name in roots_missing(first, second):
        print(f"SECOND has no folder {name}")
    print(f"not compared, skipped in FIRST: {counts(first['skipped'])}")
    own, there = set(first["own"]), {nfc(row[0]): row for row in second["entries"] if row[1] == "settings"}
    for kind in ("only in FIRST", "differs"):
        for entry in found[kind]:
            if inside(entry[0], own):
                other = there.get(nfc(entry[0])) if entry[1] == "settings" else None
                keys = f" in {', '.join(lost_settings(entry, other))}" if other else ""
                print(f"  {show(entry[0])}: {kind}{keys}; look at it")
    lost, elsewhere = compare_repos(first, second)
    print(f"{len(first['repos'])} repositories and worktrees in FIRST, {len({path for path, *_ in lost})} with a loss, "
          f"{elsewhere} refs point elsewhere in SECOND; in FIRST "
          + ", ".join(f"{sum(r.get(k, 0) for r in first['repos'].values())} {k}" for k in ("uncommitted", "unpushed")))
    for path, said, _ in lost:
        print(f"  {show(path)}: {said}")
    loss = bool(found["only in FIRST"] or found["differs"] or lost)
    if list_path:
        with private(list_path) as f:
            for kind in ("only in FIRST", "differs", "only in SECOND"):
                for entry in found[kind]:
                    f.write(f"{kind}\t{show(entry[0])}\n".encode())
            for _, _, lines in lost:
                for line in lines:
                    f.write(f"{line}\n".encode())
    print("something of FIRST is missing or differs" if loss else "SECOND holds everything of FIRST")
    return int(loss)


# --- delta ---

class Places:
    """Where a file of FIRST can go on SECOND without touching or changing anything there."""

    def __init__(self, first, second):
        paths = [row[0] for row in second["entries"] + second["skipped"]]
        self.taken = set(map(fold, paths))
        self.beside = self.taken.union(fold(row[0]) for row in first["entries"])
        self.folders = collections.defaultdict(set, {fold(name): {name} for name in second["roots"]})
        for folder in {folder for path in paths for folder in above(path)}:
            self.folders[fold(folder)].add(folder)
        self.own = set(first["own"])
        roots, self.apart, n = {fold(name) for m in (first, second) for name in m["roots"]}, "mac-delta", 1
        while self.apart in roots:
            n += 1
            self.apart = f"mac-delta-{n}"

    def free(self, path):
        key = fold(path)
        if key in self.folders or inside(key, self.taken) or inside(path, self.own) or ".git" in path.split("/"):
            return False
        if any(fold(f) in self.folders and f not in self.folders[fold(f)] for f in above(path)):
            return False  # the same folder in other letters
        return not any(key + end in self.taken or key.endswith(end) and key[:-len(end)] in self.beside for end in SIDES)

    def of(self, path):
        return path if self.free(path) else f"{self.apart}/{path}"


class Hashed:
    """A file for tarfile that hashes what it gives."""

    def __init__(self, f):
        self.f, self.sha = f, hashlib.sha256()

    def read(self, n=-1):
        data = self.f.read(n)
        self.sha.update(data)
        return data


def back_up(path, copy):
    """A copy by the backup API; the database itself is opened as a file that nobody changes."""
    with complete(path, [end for end in SIDES if os.path.isfile(path + end)]) as (whole, _):
        uri = f"file:{urllib.parse.quote(os.fsencode(whole))}?mode=ro&immutable=1"
        try:
            with contextlib.closing(sqlite3.connect(uri, uri=True)) as db:
                with contextlib.closing(sqlite3.connect(copy)) as to:
                    db.backup(to)
        except sqlite3.DatabaseError:  # a damaged one is packed as it is; its digest is checked like any other
            shutil.copyfile(whole, copy)


def pack(tar, path, name, entry):
    """Add one file as FIRST describes it; False when it is another one by now."""
    _, kind, size, digest_then = entry
    s = os.lstat(path)
    info = tarfile.TarInfo(name)
    info.mode, info.mtime = stat.S_IMODE(s.st_mode), int(s.st_mtime)
    if kind == "link":
        info.type, info.linkname = tarfile.SYMTYPE, os.readlink(path)
        tar.addfile(info)
        return info.linkname == digest_then
    if not stat.S_ISREG(s.st_mode):
        return False
    with tempfile.TemporaryDirectory(prefix="move-manifest-") as folder:
        if kind == "sqlite":
            copy = os.path.join(folder, "db")
            back_up(path, copy)
            if digest_database(copy) != (kind, size, digest_then):
                return False
            path = copy
        elif s.st_size != size or kind == "settings" and read_settings(path) != digest_then:
            return False
        with open(path, "rb") as f:
            info.size = os.fstat(f.fileno()).st_size
            data = Hashed(f)
            tar.addfile(info, data)
            return kind != "file" or data.sha.hexdigest() == digest_then


def delta(first_path, second_path, tar_path):
    check_output(tar_path)
    first, second = load(first_path), load(second_path)
    missing = roots_missing(first, second)
    if missing:
        raise Bad("\n".join([*(f"SECOND has no folder {name}" for name in missing), "What stands there is not known. "
                             "Make the folder there if there is none, and run `make` there with every root."]))
    if len({os.path.dirname(path) for path in second["roots"].values()}) > 1:
        raise Bad("the roots of SECOND do not lie in one folder, so no place to unpack is right for all of them. "
                  "Run `make` and `delta` once for each folder that holds roots.")
    found, places = split(first, second), Places(first, second)
    n = collections.Counter()
    with private(tar_path) as f, tarfile.open(fileobj=f, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for kind in ("only in FIRST", "differs"):
            for entry in found[kind]:
                root, _, rest = entry[0].partition("/")
                name = places.of(entry[0])
                try:
                    good = pack(tar, os.path.join(first["roots"][root], rest), name, entry)
                except (OSError, sqlite3.Error, ValueError) as e:
                    raise Bad(f"{show(entry[0])}: {e}") from None
                if not good:
                    raise Bad(f"{show(entry[0])} is not as the manifest says; run `make` again")
                n["apart" if name.startswith(places.apart + "/") else "in place"] += 1
    print(f"{n['in place']:,} files and links at their place, {n['apart']:,} under {places.apart}/, "
          f"{os.path.getsize(tar_path) / 1e6:,.1f} MB")
    print(f"unpack it in the folder that holds {', '.join(second['roots'])}; move an earlier {places.apart}/ away first")
    lost = {path for path, *_ in compare_repos(first, second)[0]}
    if lost:
        print(f"not in the tar: what {len(lost)} repositories lose (`compare` names them); fetch it with git")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("make", help="write down what this machine holds")
    p.add_argument("root", nargs="+")
    p.add_argument("-o", dest="out", required=True, metavar="FILE")
    p.add_argument("--exclude", action="append", default=[], metavar="PATTERN")
    p = sub.add_parser("compare", help="is anything of FIRST missing or different in SECOND")
    p.add_argument("first")
    p.add_argument("second")
    p.add_argument("--list", metavar="FILE", help="write the paths that are not equal")
    p = sub.add_parser("delta", help="pack what SECOND lacks; run it on the first machine")
    p.add_argument("first")
    p.add_argument("second")
    p.add_argument("--tar", required=True, metavar="OUT")
    a = ap.parse_args(argv)
    try:
        if a.command == "make":
            return make(a.root, a.out, a.exclude)
        if a.command == "compare":
            return compare(a.first, a.second, a.list)
        return delta(a.first, a.second, a.tar)
    except (Bad, OSError) as e:
        print(f"move_manifest: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="backslashreplace")
    sys.exit(main())
