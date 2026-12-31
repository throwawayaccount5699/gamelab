"""scripts/web_look.py: what a browser measures on made-up pages, served on a loopback port under the site's own policy.

The browser cases need GAMELAB_CHROME (a Chrome or chrome-headless-shell) and Node, and skip with their reason without it.
"""
import contextlib
import http.server
import io
import os
import socket
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import web_look  # noqa: E402

from gamelab.web.server import CSP  # noqa: E402

ROWS = "".join(f"<tr><td>row {i}</td></tr>" for i in range(60))
TABLE = f"<table><thead><tr><th>Name</th></tr></thead><tbody>{ROWS}</tbody></table>"
NAV = '<nav><a href="/clean" aria-current="page">Home</a><a href="/wide">Teams</a></nav>'
CSS = """body { margin: 0; font-size: 16px } table { border-collapse: collapse } td, th { height: 40px; padding: 0 }
nav { position: sticky; top: 0; height: 48px; display: flex; gap: 8px; background: white; z-index: 2 }
nav a { display: block; height: 48px; width: 80px } th { position: sticky; top: 48px; background: white }
"""
PAGES = {  # name: (body, more CSS)
    "clean": (NAV + TABLE, ""),
    "styled": (NAV + '<p style="color: red">text</p>', ""),
    "wide": (NAV + '<div id="wide">text</div>', "#wide { width: 2000px }"),
    "low": (NAV, "nav a { height: 29px }"),
    "covered": (NAV + TABLE, "th { top: 20px }"),
    "boxed": (NAV + f'<div id="box">{TABLE}</div>', "#box { overflow-x: auto }"),
    "tiny": (NAV + '<p>text</p><p id="p">text</p><svg viewBox="0 0 1000 100" width="250" height="25"><text y="50">'
             "unit</text></svg>", "#p { font-size: 11px } svg text { font-size: 16px }"),
    "drawn": ('<div id="root"></div><script src="/drawn.js"></script>', "#wide { width: 2000px }"),
}
DRAWN = """fetch('/slow').then(r => r.text()).then(t => setTimeout(() => {
  document.getElementById('root').innerHTML = '<nav><a href="/">Home</a></nav><div id="wide">' + t + '</div>'; }, 100));"""


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        name, _, kind = self.path.strip("/").partition(".")
        if name == "slow":
            threading.Event().wait(0.7)
            kind, text = "plain", "drawn late"
        elif kind == "js":
            kind, text = "javascript", DRAWN
        elif name in PAGES:
            body, css = PAGES[name]
            text = CSS + css if kind else (
                '<!doctype html><html lang="en"><meta name="viewport" content="width=device-width"><title>t</title>'
                f'<link rel="icon" href="data:,"><link rel="stylesheet" href="/{name}.css">{body}')
        else:
            return self.send_error(500)
        self.send_response(200)
        self.send_header("Content-Type", f"text/{kind or 'html'}; charset=utf-8")
        # the icon is a data: address only to stop the browser's own request for /favicon.ico
        self.send_header("Content-Security-Policy", CSP.replace("img-src 'self'", "img-src 'self' data:"))
        self.end_headers()
        self.wfile.write(text.encode())

    def log_message(self, *a):
        pass


def run(*argv):
    """(exit code, lines printed) of the command."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = web_look.main([str(a) for a in argv])
    return code, out.getvalue().splitlines()


class NoBrowser(unittest.TestCase):
    def refused(self, *argv, env):
        with mock.patch.dict(os.environ, env):
            if not env:
                os.environ.pop("GAMELAB_CHROME", None)
            code, lines = run("http://127.0.0.1:9/", *argv)
        self.assertEqual((code, len(lines)), (2, 1), lines)
        return lines[0]

    def test_none_named(self):
        self.assertIn("GAMELAB_CHROME", self.refused(env={}))

    def test_none_answering(self):
        with socket.socket() as s:  # bound and not listening: nothing can answer on this port
            s.bind(("127.0.0.1", 0))
            self.assertIn("no browser answers", self.refused("--cdp", s.getsockname()[1], env={}))

    def test_named_and_missing(self):
        self.assertIn("/no/such/chrome", self.refused(env={"GAMELAB_CHROME": "/no/such/chrome"}))


@unittest.skipUnless(os.environ.get("GAMELAB_CHROME"), "GAMELAB_CHROME is not set")
class Measured(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        cls.addClassCleanup(cls.httpd.server_close)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.httpd.shutdown)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_port}/"

    def line(self, page, code, width=1280):
        got, lines = run(self.base + page, "--widths", width)
        self.assertEqual((got, len(lines)), (code, 1), lines)
        return lines[0]

    def test_clean(self):
        line = self.line("clean", 0)
        for part in ("violations 0 |", "side scroll 0 px", "small targets 0 of 2", "texts under 12 px 0 |",
                     "nav 48 px, lines 1 |", "under the nav 0,", "over the first row 0,", "visible after 900 px 1 of 1",
                     "current marks 1"):
            self.assertIn(part, line)

    def test_style_attribute(self):
        self.assertIn("violations 1 (style-src-attr", self.line("styled", 1))
        got = web_look.look([self.base + "styled"] * 5, (1280,))  # the page's own event missed it in some runs
        self.assertEqual([len(m["violations"]) for m in got], [1] * 5)

    def test_side_scroll(self):
        self.assertIn("side scroll 720 px", self.line("wide", 1))
        self.assertIn("side scroll 1610 px", self.line("wide", 1, 390))

    def test_low_nav_link(self):
        self.assertIn("small targets 2 of 2, in the nav 2", self.line("low", 1))

    def test_head_under_the_nav(self):
        line = self.line("covered", 1)
        self.assertIn("under the nav 1", line)
        self.assertIn("over the first row 0", line)

    def test_head_in_a_scroll_box(self):
        line = self.line("boxed", 1)
        self.assertIn("over the first row 1", line)
        self.assertIn("visible after 900 px 0 of 0", line)  # it left the window with its box, as it should

    def test_small_text_also_in_a_scaled_drawing(self):
        self.assertIn("texts under 12 px 2 (", self.line("tiny", 1))

    def test_page_drawn_by_its_script(self):
        self.assertIn("side scroll 720 px", self.line("drawn", 1))

    def test_a_page_that_fails(self):
        self.assertIn("status 500", self.line("missing", 1))
        code, lines = run("http://127.0.0.1:9/")
        self.assertEqual((code, len(lines)), (2, 1), lines)

    def test_the_helper_answers_a_question_of_its_caller(self):
        got = web_look.look([self.base + "clean"], (390, 1280), script="document.querySelectorAll('td').length")
        self.assertEqual([(m["width"], m["extra"]) for m in got], [(390, 60), (1280, 60)])


if __name__ == "__main__":
    unittest.main()
