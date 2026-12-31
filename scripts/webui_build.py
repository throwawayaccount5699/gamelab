"""Build the React pages of the site (webui/) into one bundle that Node runs, and copy Astryx's style files and the fonts.

    .venv/bin/python scripts/webui_build.py --install   # once on each machine: the pinned packages, no install script runs
    .venv/bin/python scripts/webui_build.py             # build, when a source has changed since the last build
    .venv/bin/python scripts/webui_build.py --check     # build nothing; fail when the bundle is older than its source
    .venv/bin/python scripts/webui_build.py --gate      # build, and write the gate's pages for the Worker; commit that file

Why: the pages are JSX, and `gamelab/web/ui.py` draws them in a Node child from `webui/dist/render.cjs`. It runs this script
before it starts the child, so a build by hand is needed only to see an error early.

A page is a file in `webui/src/pages/`: the list of pages is written from the folder at each build. Everything written here
is ignored by git: `webui/dist/`, and in `gamelab/web/static/` `astryx.css`, `astryx-theme.css`, the two fonts and their licence. `webui/dist/stamp` holds the
digest of what was read and of what was written; the build is current when both still agree.

The pages of the passkey gate (`webui/src/gate/`) go into `hosting/worker/src/pages.gen.mjs`, which is committed: the Worker is
published without a build. Only `--gate` writes it, so that a forgotten one fails a test instead of being repaired unseen.

Exit codes: 0 current or built, 1 stale (`--check`) or the build failed, 2 bad use, 3 Node or the packages are missing: one
line says what to do, and the tests of the pages skip with that line.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEBUI = ROOT / "webui"
MODULES, DIST = WEBUI / "node_modules", WEBUI / "dist"
BUNDLE, STAMP = DIST / "render.cjs", DIST / "stamp"
STATIC = ROOT / "gamelab" / "web" / "static"
STYLES = {"astryx.css": ("@astryxdesign/core", "dist/astryx.css"),
          "astryx-theme.css": ("@astryxdesign/theme-neutral", "dist/theme.css")}
FONTS = {name: (f"@fontsource-variable/{package}", file) for name, package, file in (
    ("wix-madefor-display.woff2", "wix-madefor-display", "files/wix-madefor-display-latin-wght-normal.woff2"),
    ("wix-madefor-text.woff2", "wix-madefor-text", "files/wix-madefor-text-latin-wght-normal.woff2"),
    ("wix-madefor-OFL.txt", "wix-madefor-text", "LICENSE"))}  # one licence for both
LICENCE = "/* {} {}, MIT License, Copyright (c) Meta Platforms, Inc. and affiliates. */\n"  # the files carry none
GATE = ROOT / "hosting" / "worker" / "src" / "pages.gen.mjs"
INSTALL = ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"]
OLDEST_NODE = 22


def missing():
    """What this machine lacks to build and draw, in one line, or None."""
    if shutil.which("node") is None:
        return "node is not installed"
    version = subprocess.run(["node", "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    found = re.match(r"v(\d+)\.", version)
    if not found or int(found[1]) < OLDEST_NODE:
        return f"node {version or '?'} is older than {OLDEST_NODE}"
    for name, version in json.loads((WEBUI / "package.json").read_text(encoding="utf-8"))["dependencies"].items():
        try:
            if json.loads((MODULES / name / "package.json").read_text(encoding="utf-8"))["version"] == version:
                continue
        except FileNotFoundError:
            pass
        return f"run: scripts/webui_build.py --install ({name} {version} is not installed)"
    return None


def digest(files):
    h = hashlib.sha256()
    for path in files:
        data = path.read_bytes()
        h.update(f"{path.relative_to(ROOT).as_posix()} {len(data)}\n".encode())
        h.update(data)
    return h.hexdigest()


def sources():
    src = [p for p in (WEBUI / "src").rglob("*") if p.suffix in (".js", ".mjs", ".jsx", ".css")]
    return sorted([*src, WEBUI / "package.json", WEBUI / "package-lock.json", Path(__file__).resolve()])


def stamp():
    """The stamp of what is there now, or None when a written file is missing."""
    outputs = [BUNDLE, *(STATIC / name for name in (*STYLES, *FONTS))]
    if not all(p.is_file() for p in outputs):
        return None
    return f"{digest(sources())}\n{digest(outputs)}\n"


def current():
    return STAMP.is_file() and STAMP.read_text(encoding="utf-8") == stamp()


def put(path, data):
    """Replace a file in one step: a server may read it now."""
    new = path.with_name(path.name + ".new")
    new.write_bytes(data)
    new.replace(path)


def page_list():
    names = sorted(p.stem for p in (WEBUI / "src" / "pages").glob("*.jsx"))
    bad = [n for n in names if not re.fullmatch(r"[A-Z][A-Za-z0-9]*", n)]
    if bad:
        raise ValueError(f"a page file is named like NotFound.jsx, not {bad[0]}.jsx")
    lines = [f"import * as {n} from '../src/pages/{n}.jsx'" for n in names]
    return "\n".join([*lines, f"export const pages = {{ {', '.join(names)} }}", ""])


def build():
    """Bundle, copy the style files and the fonts, and write the stamp last: a build that broke off stays stale."""
    put(DIST / "pages.js", page_list().encode("utf-8"))
    read = digest(sources())  # before the bundle: a source saved during the build leaves it stale
    p = subprocess.run([str(MODULES / ".bin" / "esbuild"), "src/render.jsx", "--bundle", "--minify", "--platform=node", "--format=cjs",
                        "--jsx=automatic", "--loader:.css=text", '--define:process.env.NODE_ENV="production"', "--log-level=warning"],
                       cwd=WEBUI, capture_output=True, timeout=120)
    if p.returncode:
        raise ValueError(p.stderr.decode("utf-8", "replace").strip())
    put(BUNDLE, p.stdout)
    versions = json.loads((WEBUI / "package.json").read_text(encoding="utf-8"))["dependencies"]
    for name, (package, file) in STYLES.items():
        put(STATIC / name, LICENCE.format(package, versions[package]).encode("utf-8") + (MODULES / package / file).read_bytes())
    for name, (package, file) in FONTS.items():
        put(STATIC / name, (MODULES / package / file).read_bytes())
    put(STAMP, f"{read}\n{stamp().splitlines()[1]}\n".encode("utf-8"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--install", action="store_true", help="fetch the pinned packages; runs no install script")
    what.add_argument("--check", action="store_true", help="build nothing; exit 1 when the bundle is older than its source")
    what.add_argument("--gate", action="store_true", help="build, then write hosting/worker/src/pages.gen.mjs, which is committed")
    a = ap.parse_args(argv)

    def fail(code, why):
        print(f"webui: {why}", file=sys.stderr)
        return code
    if a.install:
        if shutil.which("npm") is None:
            return fail(3, "npm is not installed")
        return subprocess.run(INSTALL, cwd=WEBUI).returncode and 1
    why = missing()
    if why:
        return fail(3, why)
    did = "current"
    if a.check:
        if not current():
            return fail(1, "the bundle is older than its source; run scripts/webui_build.py")
    else:
        import fcntl  # not on Windows, where the lines above still answer
        DIST.mkdir(exist_ok=True)
        with open(DIST / "lock", "a") as lock:  # "w" would touch the file each time
            fcntl.flock(lock, fcntl.LOCK_EX)  # test processes start together; the second finds the first one's build
            if not current():
                try:
                    build()
                except ValueError as e:
                    return fail(1, f"the build failed: {e}")
                did = "built"
    if a.gate:
        p = subprocess.run(["node", str(BUNDLE), "gate"], capture_output=True, timeout=60)
        if p.returncode:
            return fail(1, f"the gate's pages were not drawn: {p.stderr.decode('utf-8', 'replace').strip()}")
        put(GATE, p.stdout)
    pages = len(list((WEBUI / "src" / "pages").glob("*.jsx")))
    print(f"webui: {did}, {pages} page{'' if pages == 1 else 's'}, render.cjs {BUNDLE.stat().st_size // 1000} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
