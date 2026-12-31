"""Which test files a change can affect, so that a step's check runs those and not every test.

    .venv/bin/python scripts/affected.py                 # against the merge base with origin/main, plus what is not committed
    .venv/bin/python scripts/affected.py --base REF      # against another commit
    .venv/bin/python scripts/affected.py --files A B ... # for these changed files, without asking git
    .venv/bin/python scripts/affected.py --learn DIR     # make the map from a recorded run of every test
    .venv/bin/python scripts/affected.py --verify DIR    # compare the rules with what the tests loaded
    .venv/bin/python scripts/affected.py --static        # the rules alone, without the map

Why: the gate runs every test for every change, minutes of load on all processors, and most changes touch a few files.
This answers with the test files that can see the change, and `scripts/pr_gate.py --changed` runs them. It is a step's
check and never the gate of a tree: a full run comes before anything ships.

Two sources. **The map** is what each test file loaded, opened and started in a recorded run of every test:

    .venv/bin/python scripts/flame.py run DIR --no-samples -- .venv/bin/python scripts/pytest_parts.py
    .venv/bin/python scripts/affected.py --learn DIR      # writes WORK/affected/map.json, with the commit it is of

With a map, a test file is chosen when a file it used has changed since the map's commit or since the base, itself
included. That is sound as long as a test does the same thing twice: it can only come to use another file through a
change to one it already uses. The rows of WALKS and the folder rule choose their tests with a map too, because the
reading may be done by a child process that left no record. Make the map from a run in which every test passed: a
test that failed stopped early and used less than it does. **The rules** below read the code without running it. They stand in for the map where
it knows nothing: a file added since, a test file with no record, a program that a test started and that left no
record (one run with `-I`), and a checkout with no map at all. The rules alone choose far more, because an import
inside a function counts though most tests never run it (MEASURED on this tree, one changed code file, share of all
test time: rules median 89%, map median 6%).

Rules, each with how it was confirmed (tests/test_affected.py has a hand-made tree for every one):

| Rule | What it reads |
|---|---|
| import | `import a.b`, `from a import b`, relative imports, inside functions too; every package on the way (`__init__.py`). A bare `import carry` is the module of that name in a code folder (the scripts put their own folder on the path) |
| file name | a string that is, as a whole, the file name or path of a module (`"check_personal.py"`), for code loaded or sent by its path. A sentence that names a file connects nothing, and neither does code that names a test file |
| by name | an `__init__.py` that imports by a computed name (`import_module(name)`, `iter_modules`) leads to every module of its folder |
| mention | in a test file, a module named in any string that is no docstring: `"tools.lineup"`, `"scripts/pc.py"` (a patch target, a child process). In other code only where the string starts the module: after `"-m"` in a list, or given to `import_module`, `run_module` or `__import__`. A list of names that code merely holds (the PC's allowed runs) connects nothing |
| reach | a test is affected by every file its imports and mentions lead to, however far |
| data | a changed file that is no module: every module with its path or its file name in such a string counts as changed |
| folder | a test file that names a top folder (`"docs"`) or a pattern (`"*.md"`) is affected by every such file |
| web ui | a changed file under `webui/` (the React pages, which Node reads) counts as a change of `gamelab/web/ui.py`, with a map too |
| walks | a test that reads code as data (an audit of every tool, a link check) is in WALKS with the folders it reads. A run of every test under `scripts/flame.py run` records what each test opened, and `--verify` names each file that no rule here explains: that is how a row gets into WALKS |
| everything | `pyproject.toml`, `uv.lock`, a `conftest.py`, a `tests/__init__.py`, or a module that is gone: every test |

A changed file that no rule connects to a test is named on a line of its own (`no test reads: ...`).

The last line is `affected: N of M test files, K changed files; SOURCE`, or `affected: all M test files (why)`, where
SOURCE is `map of COMMIT` or `rules only (why)`. `--list` prints the files before it, one a line. Exit codes: 0, 1
`--verify` found a file that no rule explains, 2 bad use or git failed.
"""
import argparse
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGES = ("gamelab", "tools", "scripts", "tests")
EVERYTHING = ("pyproject.toml", "uv.lock")
MENTION = re.compile(r"(?<![\w./-])(gamelab|tools|scripts|tests)((?:[./]\w+)+)")
TOKEN = re.compile(r"[\w.*-]+")
FILE_NAME = re.compile(r"(?:[\w.-]+/)*(\w+\.py)")
# Test files that read files as data, and the folders they read. MEASURED: `--verify` on a profiled run of every test
# named these 12 of 267 test files; with these rows it explains 1,017 of 1,017 test processes. "" is the whole tree.
CODE = ("gamelab/", "tools/", "scripts/")
WEBUI, WEBUI_CODE = "webui/", "gamelab/web/ui.py"
WALKS = {
    "tests/test_check_personal.py": ("",),              # the check reads every tracked file
    "tests/test_notes_names.py": ("",),                 # it looks for the notes folder's name in every tracked file
    "tests/test_no_battle.py": CODE,                    # looks for battle calls in every module
    "tests/test_lineup_acct.py": CODE,                  # tools.accounts.audit parses every module
    "tests/test_tools_accounts.py": CODE,
    "tests/test_pc_remote.py": CODE,                    # the digests of the code a run depends on
    "tests/test_affected.py": (*CODE, "tests/"),        # reads every source file to make the graph of this tree
    "tests/test_clean_streams.py": ("tests/test_clean_streams_readers_", "tests/clean_streams_readers.py"),
    "tests/test_ladder_cli.py": ("gamelab/sim/",),      # the engine's digest reads the folder
    "tests/test_lineup_history.py": ("gamelab/sim/",),
    "tests/test_push_extend.py": ("gamelab/sim/",),
    "tests/test_push_run.py": ("gamelab/sim/",),
    "tests/test_stage_pngs.py": ("gamelab/sim/",),
}


def sources(root):
    """{path relative to root: text} of every module in PACKAGES."""
    out = {}
    for package in PACKAGES:
        for path in sorted((root / package).rglob("*.py")) if (root / package).is_dir() else ():
            out[path.relative_to(root).as_posix()] = path.read_text(encoding="utf-8")
    return out


def strings(tree):
    """Every string in the code that is no docstring."""
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docs.add(id(first.value))
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


STARTERS = ("import_module", "run_module", "run_path", "__import__")
COMPUTED = ("import_module", "find_spec", "iter_modules", "walk_packages", "__import__")


def started(tree):
    """The strings with which code starts a module: the one after "-m" in a list, the argument of an import call."""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.List, ast.Tuple)):
            items = [e.value if isinstance(e, ast.Constant) and isinstance(e.value, str) else None for e in node.elts]
            out += [b for a, b in zip(items, items[1:]) if a == "-m" and b]
        elif isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name in STARTERS:
                out += [e.value for e in node.args if isinstance(e, ast.Constant) and isinstance(e.value, str)]
    return out


def computed(tree):
    """Whether the code imports a module whose name it works out."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name in COMPUTED and not (node.args and all(isinstance(e, ast.Constant) for e in node.args)):
                return True
    return False


def module_file(files, parts):
    """The file of the longest module that `parts` (a dotted name, cut) begins with, and its packages' `__init__.py`.
    A name that begins with no code folder is looked for in each of them."""
    if parts[0] not in PACKAGES:
        return [f for package in PACKAGES for f in module_file(files, [package, *parts]) if not f.endswith("__init__.py")]
    for end in range(len(parts), 1, -1):
        base = "/".join(parts[:end])
        for rel in (base + ".py", base + "/__init__.py"):
            if rel in files:
                inits = ["/".join(parts[:i]) + "/__init__.py" for i in range(1, end)]
                return [rel, *[i for i in inits if i in files]]
    return []


def imports(rel, tree, files):
    """The files that the imports of one module name."""
    out = set()
    here = rel.split("/")[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.update(module_file(files, alias.name.split(".")))
        elif isinstance(node, ast.ImportFrom):
            base = here[:len(here) - node.level + 1] if node.level else []
            base = base + (node.module.split(".") if node.module else [])
            out.update(module_file(files, base))
            for alias in node.names:
                out.update(module_file(files, base + [alias.name]))
    return out


def mentions(texts, files, whole=False):
    """The files of the modules that these strings name: `tools.lineup`, `scripts/pc.py`. `whole`: the string is the name."""
    out = set()
    for text in texts:
        for m in ([MENTION.fullmatch(text)] if whole else MENTION.finditer(text)):
            if m is None:
                continue
            parts = [m[1], *re.split(r"[./]", m[2])[1:]]
            if parts[-1] == "py":
                parts = parts[:-1]
            out.update(module_file(files, parts))
    return out


class Graph:
    """What each module leads to, read once from the text."""

    def __init__(self, root=ROOT, walks=None):
        self.files = sources(root)
        self.walks = {t: tuple(f) for t, f in (WALKS if walks is None else walks).items()}
        self.deps, self.tokens, self.text = {}, {}, {}
        for rel, text in self.files.items():
            try:
                tree = ast.parse(text, filename=rel)
            except SyntaxError:
                self.deps[rel], self.tokens[rel], self.text[rel] = set(), set(), ""
                continue
            texts = strings(tree)
            is_test = rel.startswith("tests/")
            named = mentions(texts if is_test else started(tree), self.files, whole=not is_test)
            paths = {m[1] for text in texts if (m := FILE_NAME.fullmatch(text))}
            named |= {f for f in self.files if f.rsplit("/", 1)[1] in paths and not f.endswith("__init__.py")
                      and (is_test or not f.startswith("tests/test_"))}  # code that names a test file does not load it
            if rel.endswith("__init__.py") and computed(tree):
                named |= {f for f in self.files if f.startswith(rel[:-len("__init__.py")])}
            self.deps[rel] = (imports(rel, tree, self.files) | named) - {rel}
            self.tokens[rel] = {t for text in texts for t in TOKEN.findall(text)}
            self.text[rel] = "\n".join(texts)
        self.tests = sorted(r for r in self.files if r.startswith("tests/") and r.rsplit("/", 1)[1].startswith("test_"))
        self._reach = {}

    def reach(self, rel):
        """Every file that `rel` leads to, itself included."""
        if rel not in self._reach:
            seen, todo = {rel}, [rel]
            while todo:
                for dep in self.deps.get(todo.pop(), ()):
                    if dep not in seen:
                        seen.add(dep)
                        todo.append(dep)
            self._reach[rel] = seen
        return self._reach[rel]

    def carriers(self, changed):
        """(modules that count as changed for this file, test files it affects directly, why every test or None)."""
        name = changed.rsplit("/", 1)[-1]
        top = changed.split("/", 1)[0] if "/" in changed else None
        if changed in EVERYTHING or name == "conftest.py" or changed == "tests/__init__.py":
            return set(), set(), changed
        if changed.endswith(".py") and top in PACKAGES:
            if changed not in self.files:
                return set(), set(), f"{changed} is gone"
            return {changed}, {t for t, folders in self.walks.items() if changed.startswith(folders)}, None
        suffix = "*" + name[name.rindex("."):] if "." in name else None
        modules = {r for r in self.files if name in self.tokens[r] or changed in self.text[r]}
        if changed.startswith(WEBUI) and WEBUI_CODE in self.files:
            modules.add(WEBUI_CODE)
        direct = {t for t in self.tests if (top and top in self.tokens[t]) or (suffix and suffix in self.tokens[t])}
        direct |= {t for t, folders in self.walks.items() if changed.startswith(folders)}
        return modules, direct, None

    def affected(self, changed):
        """(test files, why every test or None, changed files that no rule connects to a test)."""
        modules, direct, unread = set(), set(), []
        for file in sorted(set(changed)):
            mods, tests, everything = self.carriers(file)
            if everything:
                return list(self.tests), everything, []
            if not mods and not tests:
                unread.append(file)
            modules |= mods
            direct |= tests
        hit = [t for t in self.tests if t in direct or self.reach(t) & modules]
        if modules and not hit:
            unread.extend(sorted(m for m in modules if m in changed))
        return hit, None, unread


    def mapped(self, changed, used, added=()):
        """`affected` with a map: `used` is {test file: files it used in the recorded run}. `added`: changed files the map
        cannot know, which the rules decide. Returns (test files, why every test or None, files no test reads)."""
        changed, added = set(changed), set(added)
        for file in changed:
            if self.carriers(file)[2]:
                return list(self.tests), self.carriers(file)[2], []
        direct = set()
        for file in sorted(changed):
            mods, tests, _ = self.carriers(file)
            direct |= tests  # WALKS and the folder rule hold with a map too: a child that left no record may do the reading
            # What names a new file counts as changed; a new module is used only through a changed one. Node reads webui/ and
            # leaves no record, so the map knows none of its files.
            if file in added or file.startswith(WEBUI):
                changed |= mods
        by_rules = set(self.affected(changed)[0])
        hit = [t for t in self.tests
               if t in changed or t in direct or (changed & used[t] if t in used else t in by_rules)]
        read = set().union(*used.values()) if used else set()
        unread = sorted(f for f in changed if f not in read and f not in self.tests
                        and not self.affected([f])[0] and not any(self.carriers(f)[:2]))
        return hit, None, unread


def learn(graph, folder):
    """({test file: files it used}, processes read, programs started that left no record) of a recorded run in `folder`
    (`scripts/flame.py run`). A test file's files are what its pytest processes and the processes below them loaded,
    opened and started; for a started program with no record of its own, everything the rules say it leads to."""
    used, seen, starts, count = {}, {}, {}, 0
    for path in sorted(Path(folder).glob("loaded-*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        tests = [t for t in record.get("tests", ()) if t in graph.files]
        if not tests:
            continue
        count += 1
        files = set(record["modules"]) | set(record["opened"]) | set(record.get("started", ()))
        for t in tests:
            used.setdefault(t, set()).update(files)
            starts.setdefault(t, set()).update(record.get("started", ()))
            if record.get("child"):
                seen.setdefault(t, set()).update(record["modules"])
    unseen = 0
    for t, programs in starts.items():
        for program in programs - seen.get(t, set()):
            unseen += 1
            used[t] |= graph.reach(program) if program in graph.files else {program}
    return used, count, unseen


def map_path():
    """Where the map is kept: the work folder, never the repository. None without a work folder."""
    sys.path.insert(0, str(ROOT))
    try:
        from gamelab import paths
        folder = paths.work_dir("affected")
        paths.ensure_outside_repo(folder)
    except Exception:
        return None
    finally:
        sys.path.remove(str(ROOT))
    return Path(folder) / "map.json"


def read_map(root=ROOT, path=None):
    """({test file: files}, the map's commit) or (None, why there is none)."""
    path = map_path() if path is None else path
    if path is None or not Path(path).is_file():
        return None, "no map"
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        used, commit = {t: set(files) for t, files in data["tests"].items()}, data["commit"]
        git(root, "cat-file", "-e", f"{commit}^{{commit}}")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None, "the map cannot be read"
    except RuntimeError:
        return None, "the map is of a commit this checkout does not have"
    return used, commit


def select(root=ROOT, base=None, files=None, static=False, graph=None, path=None):
    """(test files, why every test or None, files no test reads, changed files, the source in words, the graph) for the
    change since `base`, or for `files`. With a map, what changed since the map's commit counts as changed too."""
    graph = Graph(root) if graph is None else graph
    changed = sorted(set(files)) if files else changed_files(root, base)
    used, commit = (None, "asked for") if static else read_map(root, path)
    if used is None:
        return (*graph.affected(changed), changed, f"rules only ({commit})", graph)
    since = git(root, "diff", "--name-status", "-z", "--no-renames", commit, "--").split("\0")
    status = dict(zip(since[1::2], since[0::2]))
    added = {f for f, kind in status.items() if kind == "A"}
    added |= {n for n in git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0") if n}
    every = sorted(set(changed) if files else set(changed) | set(status) | added)
    tests, everything, unread = graph.mapped(every, used, added & set(every))
    return tests, everything, unread, every, f"map of {commit[:9]}", graph


def git(root, *args):
    p = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError((p.stderr.strip().splitlines() or [f"git {args[0]}: exit {p.returncode}"])[0])
    return p.stdout


def changed_files(root=ROOT, base=None):
    """The files that differ from `base` (default: the merge base with origin/main), committed or not, deleted ones too."""
    if base is None:
        base = git(root, "merge-base", "HEAD", "origin/main").strip()
    names = git(root, "diff", "--name-only", "-z", base, "--").split("\0")
    names += git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
    return sorted({n for n in names if n})


def verify(graph, folder, known=None):
    """(test processes that loaded and opened only what the rules explain, all of them, {test file: files not explained}).

    A process counts when it ran test files. A file it loaded or opened is explained when a change to it selects one
    of them. `known`: the repository's files; one opened that is not among them
    (a temporary file) is left out."""
    ok, total, missed, selects = 0, 0, {}, {}
    for path in sorted(Path(folder).glob("loaded-*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        tests = [t for t in record["tests"] if t in graph.files]
        if not tests:
            continue
        total += 1
        reach = set().union(*(graph.reach(t) for t in tests))
        extra = set()
        for file in {m for m in record["modules"] if m in graph.files} | set(record["opened"]):
            if (file in reach or file.endswith("conftest.py") or file in EVERYTHING or file == "tests/__init__.py"
                    or (known is not None and file not in known)):
                continue
            if file not in selects:
                selects[file] = set(graph.affected([file])[0])
            if not selects[file] & set(tests):
                extra.add(file)
        if extra:
            for t in tests:
                missed.setdefault(t, set()).update(extra)
        else:
            ok += 1
    return ok, total, {t: sorted(files) for t, files in missed.items()}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", metavar="REF", help="compare with this commit (default: the merge base with origin/main)")
    ap.add_argument("--files", nargs="+", metavar="FILE", help="these changed files, without asking git")
    ap.add_argument("--list", action="store_true", help="print the test files, one a line")
    ap.add_argument("--verify", metavar="DIR", help="the loaded-*.json files of a profiled test run")
    ap.add_argument("--learn", metavar="DIR", help="write the map from the loaded-*.json files of a run of every test")
    ap.add_argument("--static", action="store_true", help="the rules alone, without the map")
    a = ap.parse_args(argv)
    graph = Graph(ROOT)
    if a.learn:
        path = map_path()
        if path is None:
            print("affected: no work folder to keep the map in", file=sys.stderr)
            return 2
        used, count, unseen = learn(graph, a.learn)
        try:
            commit = git(ROOT, "rev-parse", "HEAD").strip()
        except RuntimeError as e:
            print(f"affected: {e}", file=sys.stderr)
            return 2
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"commit": commit, "tests": {t: sorted(files) for t, files in sorted(used.items())}}, f)
        print(f"learned: {len(used)} of {len(graph.tests)} test files from {count} processes; {unseen} started programs "
              f"left no record and are read by the rules; map of {commit[:9]}")
        return 0
    if a.verify:
        try:
            known = set(git(ROOT, "ls-files", "-z").split("\0"))
        except RuntimeError as e:
            print(f"affected: {e}", file=sys.stderr)
            return 2
        ok, total, missed = verify(graph, a.verify, known)
        for test, files in sorted(missed.items()):
            print(f"not explained: {test}: {len(files)} files: {', '.join(files[:8])}{' ...' if len(files) > 8 else ''}")
        print(f"verify: {ok} of {total} test processes loaded and opened only what the rules explain")
        return 0 if ok == total else 1
    try:
        tests, everything, unread, changed, source, _ = select(ROOT, a.base, a.files, a.static, graph)
    except RuntimeError as e:
        print(f"affected: {e}", file=sys.stderr)
        return 2
    for file in unread:
        print(f"no test reads: {file}")
    if a.list:
        print("\n".join(tests))
    if everything:
        print(f"affected: all {len(graph.tests)} test files ({everything} changed)")
    else:
        print(f"affected: {len(tests)} of {len(graph.tests)} test files, {len(changed)} changed files; {source}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
