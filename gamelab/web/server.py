"""The stage browser's HTTP server (WEB-1 step 7): GET and HEAD only, loopback only.

Step 8 adds one POST route, `/api/stage/<id>/replay`, and `GET /api/job/<id>` (gamelab/web/jobs.py); every other
method and path stays as below. A POST needs the right `Host` and, when an `Origin` header is sent, the served origin.
`--allow-host NAME` (tools.web serve; env GAMELAB_WEB_ALLOW_HOST, comma separated) adds names for a reverse proxy on the same
machine (`tailscale serve`, which keeps the original Host): a `Host` exactly NAME (any case, no port) and, for a POST that
sends `Origin`, exactly `https://NAME`. Nothing else changes: no wildcard, the socket stays on 127.0.0.1.
Safety rules (ours): the socket binds 127.0.0.1; a request whose `Host` is not `127.0.0.1`, `localhost` or `[::1]` with
the served port is refused 403 (DNS rebinding); no CORS header; `Cache-Control: no-store` (a team picture, named by its
content, is cached); a Content-Security-Policy
that allows only this origin; every other method is 405. The PNG route takes `^[0-9A-Za-z._-]+\\.png$`, a numeric stage,
and a resolved path that stays under the share root (a symlink out of it is 404). The handler never plays a battle:
it reads `site.db`, the saved results and the history store (gamelab/web/data.py). Pages are rendered one at a time under one lock (the shared SQLite connections); the first build of the
status index runs outside it, and job polls and static files do not take it.
"""
import datetime
import http.server
import ipaddress
import json
import re
import sys
import threading
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from gamelab.web import account_pages, art, hero_pages, home, lore_pages, modes, modes_pages, pages, search_pages, synergy_pages, today, ui, upgrades

PNG = re.compile(r"^[0-9A-Za-z._-]+\.png$")
CARD_ROUTES = ("/modes-card/", "/stage-card/")  # a picture's name is its content: cached for good, and no lock
STATIC = re.compile(r"^[0-9A-Za-z._-]+$")
HTML = "text/html; charset=utf-8"
TYPES = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".woff2": "font/woff2", ".webp": "image/webp",
         ".svg": "image/svg+xml"}
CSP = "default-src 'self'; img-src 'self'; style-src 'self'; script-src 'self'; frame-ancestors 'none'"


class App:
    """What the handlers read: the cache (`db`), the read model (`site`), roots, banners and the squares."""

    def __init__(self, db, site, share_root, static_root=None, jobs=None, art_root=None, modes_root=None):
        self.db, self.site, self.jobs = db, site, jobs
        self.facts = None  # gamelab.web.battle_facts.Facts, set by `serve` (WEB-12); None: no times or recovered squares
        self.refresher = None  # gamelab.web.refresh.Refresher, set by `serve` (WEB-12); None: no automatic roster refresh
        self.modes_root = Path(modes_root) if modes_root else None  # `WORK/modes`, listed on every request (WEB-12)
        self.art_root = Path(art_root) if art_root else None
        self.art = art.load(db)  # the stage board's portrait map (WEB-9), read once; None when not built
        self.share_root = Path(share_root)
        self.static_root = Path(static_root) if static_root else Path(__file__).parent / "static"
        self.lock = threading.Lock()
        meta = dict(db.execute("SELECT key, value FROM meta"))
        raw = meta.get("squares")
        self.squares = json.loads(raw) if raw else None
        self.squares_key = "squares" in meta  # False: a build before the board saved its squares; "" is the build saying none
        self.stage_fields = json.loads(meta.get("stage_fields") or "null")  # None: a build before WEB-14 (`build.read_stage_fields`)
        old = [f"another {key.replace('_', ' ')} ({meta.get(key)}, now {now})" for key, now in (("pack_hash", site.pack), ("engine_digest", site.engine))
               if meta.get(key) != str(now)]
        self.banners = [OLD_BUILD] if old else []
        if old:
            print(f"web: this cache was built with {' and '.join(old)}: run the build again", file=sys.stderr)


OLD_BUILD = "The site was built before the last change of the game or the simulator. It is right again when the site has been built anew."
REPLAYED = ("same", "differ", "result")
MAX_BODY = 4096


def record_outcome(db, result, at=None):
    """Write the replayed battles of a finished job to `replays` (the cache's only table the server writes), each with the
    pack and engine of the child that played it (the job's last child only for a battle that carries none)."""
    at = at or datetime.datetime.now(datetime.timezone.utc).isoformat()
    rows = [(b["key"], b.get("engine_digest") or result["engine_digest"], b.get("pack_hash") or result["pack_hash"], b["kind"], b["new"]["result"], b["new"]["damage"],
             b["new"]["battle_secs"], at) for b in result["battles"] if b["kind"] in REPLAYED and b.get("new")]
    with db:
        db.executemany("INSERT INTO replays VALUES (?,?,?,?,?,?,?,?)", rows)
    return len(rows)


def _json(status, doc):
    return status, "application/json; charset=utf-8", (json.dumps(doc, sort_keys=True) + "\n").encode("utf-8")


PLAIN_ERRORS = {"failed": "The test battles could not be run again.", "timeout": "It took too long and was stopped.",
                "cancelled": "It was stopped."}


def job_doc(job):
    """The job as the page reads it. `error` is one plain sentence: the full text (a child's stderr with paths) is in the
    server's log only (`gamelab.web.jobs`)."""
    plain = None
    if job["error"]:
        plain = ("The battles ran, but the new result could not be saved." if job["state"] == "done"
                 else PLAIN_ERRORS.get(job["state"], "Something went wrong."))
    doc = {"job": job["id"], "state": job["state"], "stage": job["meta"].get("stage"), "error": plain,
           "battles": None}
    if job["result"]:
        doc["engine_digest"] = job["result"]["engine_digest"]
        doc["battles"] = [{**{k: b.get(k) for k in ("key", "seed", "kind", "stored", "new", "detail")},
                           **{f"{k}_damage": modes.damage_text(b[k]["damage"]) for k in ("stored", "new") if b.get(k)}} for b in job["result"]["battles"]]
    return doc


def api_job(app, job_id):
    job = app.jobs.get(job_id) if app.jobs and re.fullmatch(r"[0-9a-f]{12}", job_id) else None
    return _json(200, job_doc(job)) if job else _json(404, {"error": "no such job"})


def api_replay(app, stage, body):
    """(status, type, body) of POST /api/stage/<stage>/replay with the parsed JSON `body` ({} for none)."""
    from gamelab.web.jobs import QueueFull
    if app.db.execute("SELECT 1 FROM stages WHERE stage=?", (stage,)).fetchone() is None:
        return _json(404, {"error": "no such stage"})
    data = app.site.stage(stage)
    if not data["candidates"]:
        return _json(409, {"error": "no winning team is saved for this stage"})
    cand = data["best"]
    if "team" in body:  # the page's own key: the opaque token of the Saved teams table (pages.team_token)
        cand = next((c for c in data["candidates"] if pages.team_token(c["file"], c["winner"]["rank"]) == body["team"]), None)
        if cand is None:
            return _json(409, {"error": "no such team for this stage"})
    elif "file" in body or "rank" in body:
        cand = next((c for c in data["candidates"]
                     if c["file"] == body.get("file", c["file"]) and c["winner"]["rank"] == body.get("rank", c["winner"]["rank"])),
                    None)
        if cand is None:
            return _json(409, {"error": "no such team for this stage"})
    m = app.site.match(cand["entry"], cand["winner"])
    if not m["replay"]:
        return _json(409, {"error": m["reason"] or f"not replayable: {m['verdict']}"})
    if app.jobs is None:
        return _json(409, {"error": "replay is off in this server"})
    try:
        job = app.jobs.submit(m["rows"], {"stage": stage, "file": cand["file"], "rank": cand["winner"]["rank"]})
    except QueueFull as e:
        return _json(429, {"error": str(e)})
    return _json(200, {"job": job["id"], "state": job["state"]})


def _under(root, path):
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


MAX_PIC = art.MAX_BYTES  # one limit for /pic/ and /art/
PIC_KEY = re.compile(r"^[A-Za-z0-9_]{1,64}$")
ART_ROUTE = re.compile(r"/art/(" + "|".join(art.KINDS) + r")/([0-9]{1,9})")
SCENE_ROUTE = re.compile(r"/art/scene/([a-z][a-z-]{0,31})\.webp")


def pic_state(app, key):
    """(state, file) of glossary keyword `key`'s picture (WEB-6): `ok` with the file, `missing` when nothing is at
    `<art root>/<stored path in lower case>` (or there is no art root), `refused` for anything else the server will not serve:
    a key that is not `[A-Za-z0-9_]{1,64}`, a path not ending `.png` (any case), a symlink out of the art root, a non-file,
    a file over 4 MiB, one shorter than 24 bytes or whose first 8 bytes are not the PNG signature and bytes 12 to 16 not
    `IHDR` (the file checks are `art.png_state`, shared with `/art/`). An unknown key or one with no picture is `missing`:
    there is nothing to refuse."""
    if app.art_root is None:
        return "missing", None
    if not PIC_KEY.match(key):
        return "refused", None
    entry = hero_pages.load_glossary(app)[0].get(key)
    pic = entry.get("pic") if entry else None
    if not isinstance(pic, str) or not pic:
        return "missing", None
    if not pic.lower().endswith(".png"):
        return "refused", None
    return art.png_state(app.art_root, pic)


def art_file(app, kind, ident):
    """The picture file of `/art/<kind>/<ident>`, or None: the id is looked up in the stored map (`app.art`), so no path
    comes from the request, and the file passes `art.png_state` as `/pic/` does."""
    return art.png_file(app.art_root, art.rel(app.art, kind, ident))


def scene_file(app, name):
    """The painted scenery `<art root>/scene/<name>.webp` of the pages behind the login (static/scene.css), or None. A page stands without
    it: the style sheet has a colour under each. READ IN CODE `SCENE_ROUTE`: a name has no dot and no slash, so it stays in the folder."""
    if app.art_root is None:
        return None
    f = app.art_root / "scene" / f"{name}.webp"
    return f if f.is_file() and _under(app.art_root / "scene", f) and f.stat().st_size <= MAX_PIC else None


def pic_file(app, key):
    """The decoded picture file of glossary keyword `key`, or None (`pic_state`). The key is looked up in the glossary and
    never becomes part of a path."""
    return pic_state(app, key)[1]


def route(app, path, query):
    """(status, content type, body bytes) of a GET. The request is told to the renderer here, for this thread alone."""
    with ui.request(app, path):
        status, ctype, body = _route(app, path, query)
        if status == 404 and isinstance(body, dict) and path.split("/")[1:2] != ["404"] and not path.startswith(FILES):
            status, ctype, body = _lost(app, path, query)
        return status, ctype, ui.render(body).encode("utf-8") if isinstance(body, dict) else body


def _route(app, path, query):
    """The same, where the body may also be a document of `ui.render`."""
    if path == "/":
        return 200, HTML, home.home_doc(app)
    if path == "/lines":
        return 200, HTML, home.lines_doc(app)
    m = re.fullmatch(r"/line/(\d{1,18})", path)
    if m:
        page = pages.line_doc(app, int(m.group(1)), query)
        return (200, HTML, page) if page else (404, HTML, _nf())
    m = re.fullmatch(r"/stage/(\d{1,18})", path)
    if m:
        page = pages.stage_doc(app, int(m.group(1)), query)
        return (200, HTML, page) if page else (404, HTML, _nf())
    if path == "/modes":
        return 200, HTML, modes_pages.modes_doc(app, query)
    m = re.fullmatch(r"/modes/([^/]+)", path)
    if m:
        page = modes_pages.modes_doc(app, query, unquote(m.group(1)))
        return (200, HTML, page) if page else (404, HTML, _nf())
    m = re.fullmatch(r"/modes/([^/]+)/([^/]+)", path)
    if m:  # both parts are looked up in the folder listing, never joined into a path (gamelab/web/modes_pages.py)
        page = modes_pages.result_doc(app, unquote(m.group(1)), unquote(m.group(2)), query)
        return (200, HTML, page) if page else (404, HTML, _nf())
    if path == "/heroes":
        return 200, HTML, hero_pages.heroes_doc(app, query)
    if path == "/account":
        return 200, HTML, account_pages.account_doc(app, query)
    if path == "/today":
        return 200, HTML, today.today_doc(app, query, modes_pages._now(app))
    if path == "/upgrades":
        return 200, HTML, upgrades.upgrades_doc(app)
    if path == "/stats":
        return 200, HTML, hero_pages.stats_doc(app, query)
    if path == "/synergy":
        return 200, HTML, synergy_pages.synergy_doc(app, query)
    if path == "/guide":
        return 200, HTML, synergy_pages.guide_doc(app, query)
    if path == "/search":
        page = search_pages.search_doc(app, query)
        return (200, HTML, page) if page else (404, HTML, _nf())
    if path == "/glossary":
        return 200, HTML, hero_pages.glossary_doc(app)
    for name, make in (("/lore", lore_pages.lore_doc), ("/lore/archive", lore_pages.archive_doc), ("/lore/cases", lore_pages.cases_doc),
                       ("/lore/story", lore_pages.story_doc), ("/lore/unlisted", lore_pages.unlisted_doc)):
        if path == name:
            page = make(app, query)
            return (200, HTML, page) if page else (404, HTML, _nf())
    m = re.fullmatch(r"/lore/archive/([^/]+)", path)
    if m:
        page = lore_pages.group_doc(app, unquote(m.group(1)), query)
        return (200, HTML, page) if page else (404, HTML, _nf())
    for name, make in (("chapter", lore_pages.chapter_doc), ("line", lore_pages.line_doc), ("plot", lore_pages.plot_doc),
                       ("unlisted", lore_pages.unlisted_plot_doc)):
        m = re.fullmatch(rf"/lore/{name}/([0-9]{{1,18}})", path)
        if m:
            page = make(app, int(m.group(1)), query)
            return (200, HTML, page) if page else (404, HTML, _nf())
    m = re.fullmatch(r"/lore/talk/([0-9]{1,18})/([^/]+)", path)
    if m:
        page = lore_pages.talk_doc(app, int(m.group(1)), unquote(m.group(2)), query)
        return (200, HTML, page) if page else (404, HTML, _nf())
    m = re.fullmatch(r"/hero/([0-9]{1,18})", path)
    if m:
        page = hero_pages.hero_doc(app, int(m.group(1)), query)
        return (200, HTML, page) if page else (404, HTML, _nf())
    m = re.fullmatch(r"/static/([^/]+)", path)
    if m and STATIC.match(m.group(1)):
        f = app.static_root / m.group(1)
        if f.suffix in TYPES and f.is_file() and _under(app.static_root, f):
            return 200, TYPES[f.suffix], f.read_bytes()
        return 404, HTML, _nf()
    m = re.fullmatch(r"/api/job/([^/]+)", path)
    if m:
        return api_job(app, m.group(1))
    m = re.fullmatch(r"/pic/([^/]+)", path)
    if m:
        f = pic_file(app, m.group(1))
        if f is not None:
            return 200, "image/png", f.read_bytes()
        return 404, HTML, _nf()
    m = SCENE_ROUTE.fullmatch(path)
    if m:
        f = scene_file(app, m.group(1))
        return (200, TYPES[".webp"], f.read_bytes()) if f is not None else (404, HTML, _nf())
    m = ART_ROUTE.fullmatch(path)
    if m:
        f = art_file(app, m.group(1), int(m.group(2)))
        if f is not None:
            return 200, "image/png", f.read_bytes()
        return 404, HTML, _nf()
    m = re.fullmatch(r"/modes-card/([^/]+)/([0-9a-f]{16})\.webp", path)  # WEB-12: a mode page's team picture (gamelab.web.mode_cards)
    s = re.fullmatch(r"/stage-card/([0-9a-f]{16})\.webp", path)  # WEB-13: a stage page's
    if m or s:
        from gamelab.web import mode_cards
        f = mode_cards.served(app, unquote(m.group(1)), m.group(2)) if m else mode_cards.served_stage(app, s.group(1))
        if f is not None and _under(mode_cards.out_root(app), f):
            return 200, "image/webp", f.read_bytes()
        return 404, HTML, _nf()
    m = re.fullmatch(r"/share/(\d+)/([^/]+)", path)
    if m and PNG.match(m.group(2)):
        f = app.share_root / m.group(1) / m.group(2)
        if f.is_file() and _under(app.share_root, f):
            return 200, "image/png", f.read_bytes()
    return 404, HTML, _nf()


def _nf(message="No such page.", heading="Not found", links=(("/", "Home"), ("/search", "Search"))):
    return {"page": "NotFound", "title": heading, "banners": [], "props": {
        "heading": heading, "message": message, "links": [{"href": href, "name": name} for href, name in links]}}


FILES = ("/static/", "/api/", "/pic/", "/art/", "/share/", *CARD_ROUTES)  # no reader types these
LISTS = {"hero": ("/heroes", "All heroes"), "line": ("/lines", "All stage lines"), "stage": ("/lines", "All stage lines"), "modes": ("/modes", "Modes"),
         "lore": ("/lore", "Lore")}
THINGS = {"hero": "No hero has this address.", "stage": "No stage has this address.", "line": "No stage line has this address.",
          "modes": "No saved result has this address.", "lore": "No lore page has this address."}


def _lost(app, path, query):
    """The answer for an address that `_route` does not know. A slash too many or a capital letter leads on (308, the body is the
    right path); the page without its query, and the list that the address belongs under, are links."""
    bare = path.rstrip("/")
    first, slash, rest = bare[1:].partition("/")
    for near in dict.fromkeys((bare, f"/{first.lower()}{slash}{rest}", bare.lower())):
        if near and near != path and _route(app, near, query)[0] == 200:
            return 308, "text/plain; charset=utf-8", near.encode("ascii")
    if pages.public(app):
        links = [("/lore", "Lore"), ("/glossary", "Glossary")]
    else:
        links = [*filter(None, [LISTS.get(first.lower())]), ("/", "Home"), ("/search", "Search")]
    if query and _route(app, path, {})[0] == 200:
        return 404, HTML, _nf("This page exists, but not the part of it that the address asks for. A saved link can be out of date.",
                              links=[(path, "Open the page"), *links])
    return 404, HTML, _nf(THINGS.get(first.lower(), "No such page.") if rest else "No such page.", links=links)


LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


def parse_allow_hosts(names):
    """Lower-cased tuple of the names, or ValueError naming the first bad one (empty, scheme, slash, space, wildcard,
    port, IP address, or not a dotted host name)."""
    out = []
    for raw in names:
        n = raw.lower()
        try:
            ipaddress.ip_address(n.strip("[]"))
            raise ValueError(f"--allow-host {raw!r}: an IP address is not a host name")
        except ValueError as e:
            if "IP address" in str(e):
                raise
        labels = n.split(".")
        # fullmatch: `$` would let a name end in a newline; a last label of digits, or any "0x" label, is an IPv4 spelling the
        # resolver reads as an address (127.1, 0x7f.1), not a host name
        if (not n or len(n) > 253 or len(labels) < 2 or not all(LABEL.fullmatch(x) for x in labels)
                or labels[-1].isdigit() or any(x.startswith("0x") for x in labels)):
            raise ValueError(f"--allow-host {raw!r}: want a plain host name like box.example.ts.net "
                             "(no scheme, slash, space, wildcard or port)")
        out.append(n)
    return tuple(out)


def _failed(app, address, ex):
    """(type, body) of the 500 for an exception: a page with a way on, or plain text when the renderer is what failed or no reader sees it."""
    said = f"error: {type(ex).__name__}\n".encode()
    if address.startswith(FILES) or isinstance(ex, ui.RenderError):
        return "text/plain; charset=utf-8", said
    try:
        with ui.request(app, urlsplit(address).path):
            return HTML, ui.render(_nf(f"This page could not be made ({type(ex).__name__}). Try it again. If it stays like this, the "
                                       "server's data has a fault.", "This did not work",
                                       (("?" + urlsplit(address).query, "Try again"), ("/", "Home")))).encode("utf-8")
    except Exception:  # noqa: BLE001 - the first error is the one to report
        return "text/plain; charset=utf-8", said


def make_handler(app, port_of, allow_hosts=()):
    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "stagebrowser"
        protocol_version = "HTTP/1.0"

        def log_message(self, *a):
            pass

        def _send(self, status, ctype, body, head=False, extra=(), cache="no-store"):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            if not head:
                self.wfile.write(body)

        def _host_ok(self):
            port, host = port_of(), self.headers.get("Host")
            return host in (f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}") or \
                (host is not None and host.lower() in allow_hosts)

        def _origin_ok(self):
            port, origin, host = port_of(), self.headers.get("Origin"), (self.headers.get("Host") or "").lower()
            if origin is None:
                return True
            if host in allow_hosts:  # reached through the proxy: only its own https origin
                return origin.lower() == f"https://{host}"
            return origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}", f"http://[::1]:{port}")

        def _get(self, head):
            if not self._host_ok():
                return self._send(403, "text/plain; charset=utf-8", b"forbidden host\n", head)
            u = urlsplit(self.path)
            query = parse_qs(u.query)
            if u.path.startswith("/stage/"):  # an empty `view=` is a wrong view (404), not an absent one
                view = parse_qs(u.query, keep_blank_values=True).get("view")
                if view:
                    query["view"] = view
            try:
                if u.path == "/lines" or u.path.startswith("/line/"):
                    app.site.statuses()  # a long first build runs outside `app.lock`; later calls return the cache
                if u.path.startswith(("/api/job/", "/static/", "/art/", *CARD_ROUTES)):
                    status, ctype, body = route(app, u.path, query)  # no shared SQLite connection used
                else:
                    with app.lock:
                        status, ctype, body = route(app, u.path, query)
            except Exception as ex:  # a page that raises is a 500, not a dead server
                return self._send(500, *_failed(app, self.path, ex), head)
            if status == 308:
                return self._send(status, ctype, b"moved\n", head, extra=(("Location", body.decode("ascii") + (f"?{u.query}" if u.query else "")),))
            if status == 200 and u.path.startswith(CARD_ROUTES):
                return self._send(status, ctype, body, head, cache="private, max-age=31536000, immutable")
            if status == 200 and (ctype == TYPES[".woff2"] or u.path.startswith("/art/scene/")):  # the same on every page
                return self._send(status, ctype, body, head, cache="private, max-age=86400")
            self._send(status, ctype, body, head)

        def do_GET(self):
            self._get(False)

        def do_HEAD(self):
            self._get(True)

        def do_POST(self):
            m = re.fullmatch(r"/api/stage/(\d+)/replay", urlsplit(self.path).path)
            if not m:
                return self._no()
            if not self._host_ok() or not self._origin_ok():
                return self._send(403, "text/plain; charset=utf-8", b"forbidden host or origin\n")
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                return self._send(415, "text/plain; charset=utf-8", b"content type must be application/json\n")
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n < 0:
                    raise ValueError("negative length")
                if n > MAX_BODY:
                    return self._send(413, "text/plain; charset=utf-8", b"body too large\n")
                raw = self.rfile.read(n) if n else b""
                body = json.loads(raw.decode("utf-8")) if raw.strip() else {}
                if not isinstance(body, dict):
                    raise ValueError("body")
            except (ValueError, UnicodeDecodeError):
                return self._send(400, "text/plain; charset=utf-8", b"bad request body\n")
            try:
                with app.lock:
                    status, ctype, out = api_replay(app, int(m.group(1)), body)
            except Exception as ex:
                return self._send(500, "text/plain; charset=utf-8", f"error: {type(ex).__name__}\n".encode())
            self._send(status, ctype, out)

        def _no(self):
            self._send(405, "text/plain; charset=utf-8", b"method not allowed\n", extra=(("Allow", "GET, HEAD"),))

        do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _no
    return Handler


class _Server(http.server.ThreadingHTTPServer):
    allow_reuse_address = False  # SO_REUSEADDR would let this bind next to a listener on 0.0.0.0 (macOS)


def make_server(app, port=0, allow_hosts=()):
    """A ThreadingHTTPServer on 127.0.0.1:`port` (0 picks one); `server.server_port` says which."""
    holder = {}
    srv = _Server(("127.0.0.1", port), make_handler(app, lambda: holder["srv"].server_port, tuple(allow_hosts)))
    holder["srv"] = srv
    srv.daemon_threads = True
    return srv


def close_cache(app, db):
    """Close the cache connection `db` while holding `app.lock`.

    Handler threads are daemon threads that `server_close` does not wait for (READ IN CODE: `socketserver._Threads`
    drops daemon threads), and every handler use of the connection is under `app.lock`. A request still running at
    shutdown therefore finishes its query first, and a later one gets a 500 with `error: ProgrammingError` (from
    `_get`), except `/search`, whose `search.built` catches the failure and answers the "no search index" page.
    Closing twice does not raise.
    """
    with app.lock:
        db.close()
