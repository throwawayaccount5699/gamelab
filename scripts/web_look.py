"""Measure web pages in a real browser: policy violations, side scroll, small targets, small text, covered table heads.

    .venv/bin/python scripts/web_look.py URL [URL...] [--widths 390,1280] [--chrome FILE | --cdp PORT]

One line a page and width. Why: the server's tests read markup, and none of this can be seen in markup. The page is
measured after its scripts have drawn it, by elements and roles and by no class name.

The browser is the file named by --chrome or GAMELAB_CHROME (a Chrome or chrome-headless-shell; its libraries come from
the caller's LD_LIBRARY_PATH). It runs as a child with a temporary profile and ends with this command. --cdp uses a
browser that already listens on that loopback port instead, in tabs of its own. The other half is web_look.mjs, for Node 22.

Reported, and a problem (exit 1): a violation of the page's Content-Security-Policy, side scroll, a target in the nav
less than 44 px high or 24 px wide, a text under 12 px, a table head under the nav or over its first data row, a sticky
head that is gone after a scroll of 900 px while its table is on the screen, a status of 500 or more. Reported only:
small targets outside the nav, the nav's height and lines, marks of the current page, heads that are not sticky.

Exit codes: 0 no problem, 1 a problem, 2 nothing was measured or not everything: no browser, no Node, a page that does
not load, bad use. Tests import `look` and `problems`.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

WIDTHS = (390, 1280)


class Stop(Exception):
    """Nothing can be measured; the text says why in one line."""


def look(urls, widths=WIDTHS, chrome=None, cdp=None, script=None):
    """One dict a page and width (keys: `measure` in web_look.mjs). `script` is a JavaScript expression that is evaluated in
    each drawn page; its value is under `extra`. Raises Stop."""
    chrome = chrome or os.environ.get("GAMELAB_CHROME")
    if cdp:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{cdp}/json/version", timeout=5).close()
        except OSError as e:
            raise Stop(f"no browser answers on port {cdp}: {e}") from None
    elif not chrome:
        raise Stop("no browser: set GAMELAB_CHROME or give --chrome FILE or --cdp PORT")
    elif not shutil.which(chrome):
        raise Stop(f"no browser: {chrome} is no program")
    node = shutil.which("node")
    if not node:
        raise Stop("Node is missing (docs/design.md, External tools)")
    with tempfile.TemporaryDirectory(prefix="web-look-", ignore_cleanup_errors=True) as profile:
        ask = {"urls": list(urls), "widths": list(widths), "chrome": chrome, "profile": profile, "cdp": cdp, "script": script}
        done = subprocess.run([node, str(Path(__file__).with_suffix(".mjs"))], input=json.dumps(ask), text=True,
                              encoding="utf-8", capture_output=True)
    if done.returncode:
        raise Stop((done.stderr.strip().splitlines() or [f"node ended with {done.returncode}"])[-1])
    return [json.loads(line) for line in done.stdout.splitlines()]


def problems(m):
    """What is wrong with one measured page, as short names; empty when nothing is."""
    heads = m["heads"]
    found = {
        "violations": m["violations"], "side scroll": m["sideScroll"], "small nav targets": m["smallInNav"],
        "small text": m["tiny"], "head under the nav": any(h["covered"] for h in heads),
        "head over its first row": any(h["over"] for h in heads),
        "sticky head gone": any(h["sticky"] and h["kept"] is False for h in heads), "status": m["status"] >= 500,
    }
    return [name for name, bad in found.items() if bad]


def line(m):
    def count(names):
        return f"{len(names)} ({names[0]})" if names else "0"

    heads, in_view = m["heads"], [h for h in m["heads"] if h["kept"] is not None]
    parts = [
        f"violations {count(m['violations'])}", f"side scroll {m['sideScroll']} px",
        f"small targets {len(m['small'])} of {m['targets']}, in the nav {count(m['smallInNav'])}",
        f"texts under 12 px {count(m['tiny'])}", f"nav {m['navHeight']} px, lines {m['navLines']}",
        f"heads under the nav {count([h['name'] for h in heads if h['covered']])}, "
        f"over the first row {count([h['name'] for h in heads if h['over']])}, "
        f"visible after {m['scrolled']} px {sum(h['kept'] for h in in_view)} of {len(in_view)}",
        f"current marks {m['current']}",
    ]
    if m["status"] != 200:
        parts.insert(0, f"status {m['status']}")
    if m["address"] != m["url"]:
        parts.insert(0, f"led to {m['address']}")
    if not m["settled"]:
        parts.append("still loading when measured")
    return f"{m['url']} at {m['width']}: " + " | ".join(parts)


def widths(text):
    found = [int(w) for w in text.split(",")]
    if min(found) < 1:
        raise ValueError(text)
    return found


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("urls", nargs="+", metavar="URL")
    ap.add_argument("--widths", type=widths, default=WIDTHS, help="window widths in px, by comma (390,1280)")
    ap.add_argument("--chrome", help="the browser's file, instead of GAMELAB_CHROME")
    ap.add_argument("--cdp", type=int, metavar="PORT", help="use the browser that listens on this loopback port")
    a = ap.parse_args(argv)
    try:
        found = look(a.urls, a.widths, a.chrome, a.cdp)
    except Stop as e:
        print(f"web_look: {e}", file=sys.stderr)
        return 2
    for m in found:
        print(line(m))
    return 1 if any(problems(m) for m in found) else 0


if __name__ == "__main__":
    sys.exit(main())
