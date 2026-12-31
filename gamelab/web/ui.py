"""Draws a page with React: a document (plain data) goes to a Node child, the finished HTML comes back.

A page function returns `{"page": "Today", "title": "Today", "props": {...}}`: `page` is a file of `webui/src/pages/` and `props`
must fit the `shape` which that file exports. `render(doc)` adds what the shell needs (`request`) and returns the whole page.
Rules and state words are decided in Python; the page only draws them. How to add a page: docs/web/README.md, "Pages in React".

What a caller can count on:

- `render` returns a whole page or raises `RenderError`, whose text starts with the page's name and names the path of a wrong
  key. There is never a part of a page.
- One child for the process, one question at a time. A child that has died is started again once for a page; one that gives
  no answer in SECONDS is ended, and the page is not asked again.
- Answers come over a descriptor of their own: what the child's code writes to stdout goes to this process's stderr.
- The child ends when this process does, however it ends: its input closes then.
- A changed source is built when the child starts (`scripts/webui_build.py`), so a server shows it after a restart, and
  every page of one export comes from one bundle.
"""
import contextlib
import contextvars
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
BUILD = ROOT / "scripts" / "webui_build.py"
BUNDLE = ROOT / "webui" / "dist" / "render.cjs"
SECONDS = 30  # for one page; the largest measured took 0.02 s


class RenderError(RuntimeError):
    """A page could not be drawn."""


class Missing(RenderError):
    """This machine has no Node or not the packages; the text says what to do. Tests skip with it."""


def built():
    """The path of the bundle, built now if a source changed. Raises Missing, or RenderError when the build fails."""
    p = subprocess.run([sys.executable, str(BUILD)], capture_output=True, text=True, encoding="utf-8", timeout=180)
    if p.returncode:
        raise (Missing if p.returncode == 3 else RenderError)(p.stderr.strip().removeprefix("webui: "))
    return BUNDLE


def build_no_more():
    """This process draws with the bundle that its parent has built: the processes of an export must not all build it."""
    _RENDERER.command = ["node", str(BUNDLE)]


def _misfit(value, path):
    """`path: why` of the first value that JSON cannot carry, or None."""
    if isinstance(value, dict):
        if not all(isinstance(k, (str, int)) for k in value):
            return f"{path}: a key that is no text"
        items = [(f"{path}.{k}", v) for k, v in value.items()]
    elif isinstance(value, (list, tuple)):
        items = [(f"{path}[{i}]", v) for i, v in enumerate(value)]
    else:
        try:
            json.dumps(value, allow_nan=False)
        except TypeError:
            return f"{path}: {type(value).__name__} is no text, number, list or dict"
        except ValueError:
            return f"{path}: {value} is no number that JSON has"
        return None
    return next(filter(None, (_misfit(v, p) for p, v in items)), None)


class Renderer:
    """One Node child and the lock around it. Without `command` the child runs the current bundle, built first when a source changed."""

    def __init__(self, command=None, seconds=SECONDS):
        self.command, self.seconds = command, seconds
        self.lock = threading.Lock()
        self.child = self.replies = None

    def render(self, doc):
        """The page of a document that has its `shell`."""
        page = doc.get("page")
        try:  # ASCII only: Node's readline also ends a line at U+2028
            line = json.dumps(doc, allow_nan=False, separators=(",", ":")).encode("ascii") + b"\n"
        except (TypeError, ValueError) as e:
            raise RenderError(f"{page}: {_misfit(doc, 'doc') or e}") from e
        with self.lock:
            reply = self._ask(line, page) or self._ask(line, page)
        if reply is None:
            raise RenderError(f"{page}: the renderer ended twice without an answer")
        if "error" in reply:
            raise RenderError(reply["error"])
        return reply["html"]

    def _ask(self, line, page):
        """The child's reply, or None when it ended without a whole one."""
        if self.child is None:
            self._start()
        late = threading.Event()

        def stop(child=self.child):
            late.set()
            child.kill()  # ends the write or the read below, whichever waits
        timer = threading.Timer(self.seconds, stop)
        timer.daemon = True
        reply = b""
        try:
            timer.start()
            with contextlib.suppress(BrokenPipeError):
                self.child.stdin.write(line)
                self.child.stdin.flush()
                reply = self.replies.readline()
        finally:
            timer.cancel()
            if not reply.endswith(b"\n"):  # an interrupt too: the next page must not get this one's answer
                self.close()
        if reply.endswith(b"\n"):
            return json.loads(reply)
        if late.is_set():
            raise RenderError(f"{page}: no answer in {self.seconds} s")
        return None

    def _start(self):
        command = self.command or ["node", str(built())]
        read, write = os.pipe()
        try:
            self.child = subprocess.Popen([*command, "serve", str(write)], stdin=subprocess.PIPE, stdout=2, pass_fds=(write,))
            self.replies = os.fdopen(read, "rb")
        except BaseException:
            os.close(read)
            raise
        finally:
            os.close(write)  # the child's copy is the only one, so its end closes the pipe

    def close(self):
        """End the child; the next page starts another."""
        child, self.child = self.child, None
        if child is None:
            return
        child.kill()
        child.wait()
        self.replies.close()
        with contextlib.suppress(OSError):  # what was not written yet has nobody to read it
            child.stdin.close()


_RENDERER = Renderer()
# Outside a request a page is drawn for the site: the export refuses a public page with that navigation.
_SHELL = contextvars.ContextVar("shell", default={"audience": "site", "hosted": False, "current": "", "section": "", "banners": []})
# The entry of the navigation for a page below it, by the first part of its path.
BELOW = {"line": "/lines", "stage": "/lines", "hero": "/heroes"}
ENTRIES = ("/", "/lines", "/today", "/upgrades", "/account", "/modes", "/heroes", "/stats", "/synergy", "/guide", "/glossary", "/lore")


def section(path):
    """The address of the navigation's entry that the page `path` belongs to, "" for none."""
    first = path.split("/")[1] if path.startswith("/") else None
    entry = BELOW.get(first, f"/{first}")
    return entry if entry in ENTRIES else ""


@contextlib.contextmanager
def request(app, path):
    """While it is open, `render` in this thread draws for this app (the site's or the public one) and this address."""
    token = _SHELL.set({"audience": "public" if getattr(app, "public", False) else "site",
                        "hosted": bool(getattr(app, "hosted", None)), "current": path, "section": section(path),
                        "banners": list(app.banners)})
    try:
        yield
    finally:
        _SHELL.reset(token)


def render(doc):
    """The whole page of a page function's document, as text. A document may hold `banners` of its own, shown in place of the
    app's. Raises RenderError."""
    shell = _SHELL.get()
    if "banners" in doc:
        shell = {**shell, "banners": list(doc["banners"])}
    return _RENDERER.render({**{k: v for k, v in doc.items() if k != "banners"}, "shell": shell})
