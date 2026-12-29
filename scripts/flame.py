"""Where a command's time goes, as a flame graph, with the standard library only.

    .venv/bin/python scripts/flame.py run DIR -- CMD [ARG...]      # CMD and every Python process it starts sample themselves
    .venv/bin/python scripts/flame.py run DIR --no-samples -- CMD  # only what each process loaded, opened and started
    .venv/bin/python scripts/flame.py svg DIR OUT.svg [--title T] [--only REGEX] [--top N]   # one picture of all of them
    .venv/bin/python scripts/flame.py top DIR [--only REGEX] [--top N]                       # the table without the picture

Why: "it is slow" needs a place. A profiler from outside (py-spy) needs root on macOS and an install; this needs neither,
so it also runs on the PC and in CI. `run` puts a `sitecustomize.py` on PYTHONPATH, so each Python process below CMD starts
a thread that looks at every other thread's stack each 5 ms and adds the time since its last look to that stack. A
process started with `-I` or `-E` ignores PYTHONPATH and is not seen.

What a process leaves in DIR when it ends:
- `stacks-<pid>.folded`: `file.py:function;file.py:function <milliseconds>` per stack, the format flame graph tools read.
- `loaded-<pid>.json`: the command line, the test files it ran (from pytest's arguments; a process below a test run has
  them from its parent, with `child` true), the modules of this repository it had loaded, the files of this repository
  it opened for reading, and the files of this repository it started as a program (`started`). `scripts/affected.py
  --learn DIR` makes the map of what each test file depends on from that, and `--verify DIR` compares it with what the
  rules read from the text.

Limits. Time inside C code (the Lua engine, sqlite, a child process being waited for) shows as the Python line that
called it. A process that is killed leaves nothing. Sampling costs a few percent, so compare runs that both had it.
Function names of the game's own code never appear: the engine is one frame here. A test that interrupts its own wait
with a signal can hang while it is sampled (MEASURED: 1 of 10,997 tests); `--no-samples` starts no thread.

Exit codes of `run`: CMD's. Of `svg` and `top`: 0, 1 no samples in DIR, 2 bad use.
"""
import argparse
import atexit
import collections
import html
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = "GAMELAB_FLAME"
ENV_TESTS = "GAMELAB_FLAME_TESTS"      # the test files of the pytest process above this one
ENV_EVERY = "GAMELAB_FLAME_EVERY"      # "0": no samples
STARTS = ("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn")
EVERY = 0.005  # seconds between two looks
HOOK = "import os\nif os.environ.get({env!r}):\n    import importlib.util as u\n    s = u.spec_from_file_location(" \
       "'gamelab_flame', {path!r})\n    m = u.module_from_spec(s)\n    s.loader.exec_module(m)\n    m.start(os.environ[{env!r}])\n"


def test_files(argv):
    """The test files that a pytest command line names, also through its `@file` of ids."""
    names = []
    for arg in argv:
        if arg.startswith("@"):
            try:
                names += Path(arg[1:]).read_text(encoding="utf-8").split()
            except OSError:
                pass
        else:
            names.append(arg)
    out = {n.split("::")[0] for n in names}
    return sorted(n for n in out if re.fullmatch(r"(?:\S*/)?tests/test_\w+\.py", n))


def programs(args, root, cwd=None):
    """The files of this repository that a command starts as Python programs: the script of a `python` command line, the
    module after its `-m`, or a `.py` file that is itself the command. Each is looked for from `cwd`, the folder the
    command starts in (default: this process's): a command that a test starts in a made-up tree names that tree's
    files, not this repository's. A `.py` file that is only an argument (`git diff -- tools/x.py`) starts nothing.
    `args`: what the audit event gave; each list in it is a command line, each string one for a shell."""
    cwd = Path(os.getcwd() if cwd is None else os.fsdecode(cwd))
    lines, found, out = [], [], set()
    for item in args:
        if isinstance(item, (list, tuple)):
            lines.append([os.fsdecode(w) for w in item if isinstance(w, (str, bytes, os.PathLike))])
        elif isinstance(item, (str, bytes)):
            for part in re.split(r"&&|\|\||[;|\n]", os.fsdecode(item)):
                lines.append(part.split())
    for words in lines:
        if words and words[0].endswith(".py"):
            found.append([words[0]])
        for i, word in enumerate(words):
            if not re.fullmatch(r"python[\d.]*", os.path.basename(word)):
                continue
            j = i + 1
            while j < len(words):
                w = words[j]
                if w == "-m" and j + 1 < len(words):
                    if re.fullmatch(r"[\w.]+", words[j + 1]):
                        base = cwd.joinpath(*words[j + 1].split("."))
                        found.append([base.with_suffix(".py"), base / "__main__.py"])
                    break
                if w in ("-X", "-W"):
                    j += 2
                elif w.startswith("-") and w != "-c":
                    j += 1
                else:
                    if w.endswith(".py"):
                        found.append([w])
                    break
    for names in found:
        for name in names:
            path = Path(name) if os.path.isabs(name) else cwd / name
            try:
                rel = path.resolve().relative_to(root)
            except (OSError, ValueError):
                continue
            if path.is_file():
                out.add(rel.as_posix())
    return out


def start(folder, every=None, root=ROOT):
    """Sample this process from now on, and write its two files into `folder` when it ends. `every` 0: no samples."""
    counts, opened, started, stop = collections.Counter(), set(), set(), threading.Event()
    prefix = str(root) + os.sep
    if every is None:
        every = 0 if os.environ.get(ENV_EVERY) == "0" else EVERY
    argv = list(getattr(sys, "orig_argv", sys.argv))
    tests, child = test_files(argv), False
    if tests:
        os.environ[ENV_TESTS] = " ".join(tests)  # for the processes this one starts
    elif os.environ.get(ENV_TESTS):
        tests, child = os.environ[ENV_TESTS].split(), True

    def loop():
        me, last = threading.get_ident(), time.perf_counter()
        while not stop.wait(every):
            now = time.perf_counter()
            weight, last = max(1, round((now - last) * 1000)), now
            for tid, frame in sys._current_frames().items():
                if tid == me:
                    continue
                stack = []
                while frame is not None:
                    code = frame.f_code
                    stack.append(f"{os.path.basename(code.co_filename)}:{code.co_name}")
                    frame = frame.f_back
                counts[";".join(reversed(stack))] += weight

    def audit(event, args):
        if event == "open" and isinstance(args[0], str) and args[0].startswith(prefix) and "w" not in (args[1] or "r") \
                and "a" not in (args[1] or "r"):
            opened.add(args[0][len(prefix):])
        elif event in STARTS:
            try:
                if event == "subprocess.Popen":
                    started.update(programs(args[1:2], root, args[2]))
                else:
                    started.update(programs(args, root))
            except Exception:
                pass  # a command line that cannot be read is one start not seen, never a failed test

    def done():
        if stop.is_set():
            return
        stop.set()
        try:
            base = Path(folder)
            base.mkdir(parents=True, exist_ok=True)
            if every:
                with open(base / f"stacks-{os.getpid()}.folded", "w", encoding="utf-8", newline="\n") as f:
                    for stack, ms in counts.items():
                        f.write(f"{stack} {ms}\n")
            modules = sorted({m.__file__[len(prefix):] for m in list(sys.modules.values())
                              if getattr(m, "__file__", None) and m.__file__.startswith(prefix)
                              and not m.__file__[len(prefix):].startswith(".venv")})
            record = {"argv": argv, "tests": tests, "child": child, "modules": modules, "started": sorted(started),
                      "opened": sorted(o for o in opened if not o.startswith((".venv", ".git/")) and "__pycache__" not in o)}
            with open(base / f"loaded-{os.getpid()}.json", "w", encoding="utf-8", newline="\n") as f:
                json.dump(record, f)
        except OSError:
            pass  # a profile that cannot be written must not fail the command it watched

    if every:
        threading.Thread(target=loop, daemon=True, name="flame").start()
    sys.addaudithook(audit)
    atexit.register(done)
    try:  # a worker of a process pool leaves through os._exit, which runs these and not atexit
        import multiprocessing.util
        multiprocessing.util.Finalize(None, done, exitpriority=0)
    except Exception:
        pass
    return done


def read(folder, only=None):
    """{stack: milliseconds} of every process in `folder`; `only` keeps the stacks that the pattern finds something in."""
    total = collections.Counter()
    for path in sorted(Path(folder).glob("stacks-*.folded")):
        for line in path.read_text(encoding="utf-8").splitlines():
            stack, _, ms = line.rpartition(" ")
            if stack and (only is None or re.search(only, stack)):
                total[stack] += int(ms)
    return total


def table(total, top=25):
    """Lines: the functions with the most time of their own, then with the most time below them."""
    whole = sum(total.values()) or 1
    own, below = collections.Counter(), collections.Counter()
    for stack, ms in total.items():
        frames = stack.split(";")
        own[frames[-1]] += ms
        for frame in set(frames):
            below[frame] += ms
    lines = [f"{whole / 1000:.1f} s sampled. Own time:"]
    lines += [f"  {100 * ms / whole:5.1f}%  {name}" for name, ms in own.most_common(top)]
    lines.append("With everything they call:")
    lines += [f"  {100 * ms / whole:5.1f}%  {name}" for name, ms in below.most_common(top)]
    return lines


def svg(total, title, width=1800, row=17, least=0.0008):
    """The flame graph as SVG text: the widest stacks first, a box per function, its share in the tooltip."""
    tree = {"ms": 0, "kids": {}}
    for stack, ms in total.items():
        node = tree
        node["ms"] += ms
        for name in stack.split(";"):
            node = node["kids"].setdefault(name, {"ms": 0, "kids": {}})
            node["ms"] += ms
    whole, boxes, deepest = tree["ms"] or 1, [], 0
    todo = [(tree, 0, 0)]
    while todo:
        node, x, depth = todo.pop()
        deepest = max(deepest, depth)
        for name, kid in sorted(node["kids"].items(), key=lambda kv: -kv[1]["ms"]):
            if kid["ms"] / whole >= least:
                boxes.append((x, depth, kid["ms"], name))
                todo.append((kid, x, depth + 1))
            x += kid["ms"]
    height, scale = (deepest + 3) * row + 30, (width - 16) / whole
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" font-family="Menlo,monospace" '
           f'font-size="11">', '<rect width="100%" height="100%" fill="#fff"/>',
           f'<text x="8" y="16" font-size="14">{html.escape(title)} ({whole / 1000:.1f} s sampled)</text>']
    for x, depth, ms, name in boxes:
        w, px, y = ms * scale, 8 + x * scale, height - (depth + 2) * row
        hue = 10 + sum(name.split(":")[0].encode()) % 45  # one colour per file, the same in every picture
        label = f'<text x="{px + 3:.1f}" y="{y + 12}">{html.escape(name[:int(w / 6.6)])}</text>' if w > 40 else ""
        out.append(f'<g><title>{html.escape(name)} {100 * ms / whole:.1f}% ({ms / 1000:.1f} s)</title>'
                   f'<rect x="{px:.1f}" y="{y}" width="{max(w, 0.3):.1f}" height="{row - 1}" fill="hsl({hue},85%,62%)" '
                   f'rx="2"/>{label}</g>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def run(folder, command, env=None, samples=True):
    """Run `command` with sampling switched on for every Python process below it; returns its exit code."""
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="flame_site_") as site:
        Path(site, "sitecustomize.py").write_text(HOOK.format(env=ENV, path=str(Path(__file__).resolve())),
                                                  encoding="utf-8")
        env = dict(os.environ if env is None else env)
        env[ENV] = str(folder)
        env.pop(ENV_TESTS, None)
        env[ENV_EVERY] = "" if samples else "0"
        env["PYTHONPATH"] = os.pathsep.join(p for p in (site, env.get("PYTHONPATH")) if p)
        return subprocess.run(command, env=env).returncode


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a command with sampling on")
    r.add_argument("folder")
    r.add_argument("command", nargs=argparse.REMAINDER)
    for name in ("svg", "top"):
        p = sub.add_parser(name, help="draw the picture" if name == "svg" else "print the table")
        p.add_argument("folder")
        if name == "svg":
            p.add_argument("out")
            p.add_argument("--title", default="")
        p.add_argument("--only", metavar="REGEX", help="only stacks in which this is found")
        p.add_argument("--top", type=int, default=25, metavar="N")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        command, samples = list(a.command), True
        if command[:1] == ["--no-samples"]:
            command, samples = command[1:], False
        command = command[1:] if command[:1] == ["--"] else command
        if not command:
            ap.error("run needs a command after --")
        return run(a.folder, command, samples=samples)
    try:
        total = read(a.folder, a.only)
    except re.error as e:
        ap.error(f"--only: {e}")
    if not total:
        print(f"flame: no samples in {a.folder}")
        return 1
    if a.cmd == "svg":
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(svg(total, a.title or str(a.folder)))
    print("\n".join(table(total, a.top)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
