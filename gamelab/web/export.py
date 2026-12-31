"""The hosted copy of the site (WEB-15): every address the site links to, rendered once and packed into files.

Why: the site must be readable with this computer off, on a host that only stores files. `export` asks the site's own router
(`server.route`) for each address reached by following links from `/`, plus each hero's quality pages, and writes the replies
in the format of `hosting/vectors.json`, which the Worker in `hosting/worker/` reads. No file of the work folder is copied by
any other path, so a capture, a login or a store cannot be in the copy.

Two copies share the files. The full one is for a request with a session. The public one (`PUBLIC_PAGES`: glossary and lore)
is for a visitor and is rendered a second time by `PublicApp`: its database connection may read the tables of
`PUBLIC_TABLES` only, and everything else it is asked for raises. A use is recorded where it happens, because the site's pages
catch errors, and one recorded use fails the export. A link of a public page to a closed address becomes plain text.

Every stored file, public ones too, is encrypted (`seal`) with a key of `WORK/keys/site.cipher`, so that a file served or listed
without the Worker says nothing. The nonce is a keyed function of the file's name and content: one key never meets one nonce with
two contents, and an unchanged file keeps its bytes, so it is not uploaded again. Without the key file the key is all zeros, and
`deployable` refuses the copy.

`check` reads what is stored, not what was rendered: it opens every file, reads each page uncompressed, and looks for each value in `WORK/keys/` and
each entry of the local personal list. It fails closed: without key files, without a usable list, or with a file it cannot
take apart, `CannotCheck` is raised and nothing is published. It does not see the pixels of a picture.

Two rules clear a hit of the personal list, never one of a key (maintainer decision, WEB-15), each on a list of page kinds; a
reply of any other or unknown kind has neither:
- a listed decimal inside a longer number, on the pages of `GAME_PAGES`: `inside_longer`;
- a text of the game itself, on the pages of `PUBLIC_PAGES`: a line of `WORK/keys/hosting.allow`, which counts only while its
  text is a whole entry of the language table the cache was built from: `load_allowed`.
"""
import base64
import collections
import concurrent.futures
import contextlib
import gzip
import hashlib
import hmac
import html
import importlib.util
import json
import multiprocessing
import os
import re
import shutil
import sqlite3
import struct
import time
import unicodedata
import zlib
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from gamelab.paths import REPO_ROOT, ensure_outside_repo
from gamelab.web import ui

FILE_SEGMENTS = ("art", "modes-card", "pic", "share", "stage-card")
PACK_TYPES = ("text/html; charset=utf-8", "text/css; charset=utf-8", "text/javascript; charset=utf-8",
              "application/json; charset=utf-8", "font/woff2", "image/webp", "image/svg+xml")
SEARCH, TITLES, NOT_FOUND = "/search", "/search/titles.json", "/404"
DEVICE = "/auth/device"  # the Worker's page that signs out: a page of the full copy may link it, and it is not in the copy
PUBLIC_PAGES = ("/glossary", "/lore", "/lore/archive", "/lore/archive/[^/]+", "/lore/cases", "/lore/story", "/lore/chapter/[0-9]+",
                "/lore/line/[0-9]+", "/lore/talk/[0-9]+/[^/]+", "/lore/plot/[0-9]+")
# Pages of game data behind the login and outside the account section: where a listed decimal may be part of a longer number
GAME_PAGES = ("/line/[0-9]+", "/stage/[0-9]+", "/heroes", "/hero/[0-9]+", "/stats", "/synergy")
PUBLIC_TABLES = ("glossary", "lore_docs", "lore_plots")
# The whole navigation of a visitor's page, byte for byte: the export believes no mark in the page. Only the current page may be marked.
PUBLIC_LINKS = (("/lore", "Lore"), ("/glossary", "Glossary"), ("/", "Sign in"))
PUBLIC_NAV = re.compile('<nav data-nav="public">' + "".join(
    f'<a href="{re.escape(to)}"(?: aria-current="(?:page|true)")?>{re.escape(label)}</a>' for to, label in PUBLIC_LINKS) + "</nav>")
NO_PREFIX = "0" * 32  # the folder name while WORK/keys/site.prefix does not exist: never deployed
MAX_FILES, MAX_FILE = 18000, 4 * 1024 * 1024  # below the host's 20,000 files a version; a file the Worker opens well inside 10 ms
COPY = "/static/copy.js"  # the one reply that holds the date, so an unchanged page stays the same from one export to the next
FOOTER = '<p class="muted" id="copy">A copy of the site.</p><script src="/static/copy.js" defer></script>'
DRAW_SECONDS = 60
BATCH = 24
PART = 64  # files a process checks at a time
END = b"</body></html>\n"


# ---- addresses, keys and packs: hosting/vectors.json -----------------------------------------------------------------

def _decode(text):
    if re.search(r"%(?![0-9A-Fa-f]{2})", text):
        raise ValueError("a bad escape")
    return unquote(text, errors="strict")  # UnicodeDecodeError is a ValueError


def key_of(address):
    """The key text of `address`; ValueError when it has none."""
    path, _, query = address.partition("#")[0].partition("?")
    if not path.startswith("/"):
        raise ValueError("not an address of the site")
    pairs = [[_decode(x.replace("+", " ")) for x in piece.partition("=")[::2]] for piece in query.split("&") if piece]
    pairs.sort(key=lambda p: [x.encode("utf-16-be") for x in p])  # JavaScript's order of strings
    return json.dumps([[_decode(s) for s in path[1:].split("/")], pairs], ensure_ascii=False, separators=(",", ":"))


def digest_of(address, public=False):
    return hashlib.sha256((("public:" if public else "") + key_of(address)).encode("utf-8")).hexdigest()


def file_type(address):
    """The type of an address that is stored as a file of its own, None for one in a pack."""
    path = address.partition("?")[0]
    if path[1:].partition("/")[0] not in FILE_SEGMENTS:
        return None
    return "image/webp" if path.endswith(".webp") else "image/png"


def pack_bytes(entries):
    """One pack of `entries` {digest: (type, gzip bytes)}; the same entries give the same bytes."""
    head, bodies, at = {}, [], 0
    for digest in sorted(entries):
        ctype, body = entries[digest]
        head[digest] = [at, len(body), ctype]
        bodies.append(body)
        at += len(body)
    text = json.dumps(head, sort_keys=True, separators=(",", ":")).encode("ascii")
    return struct.pack(">I", len(text)) + text + b"".join(bodies)


def read_pack(data):
    """{digest: (type, gzip bytes)} of a pack; ValueError when a byte of it is not accounted for."""
    size = struct.unpack(">I", data[:4])[0] if len(data) >= 4 else len(data)
    if len(data) < 4 + size:
        raise ValueError("a cut pack")
    out, at, body = {}, 0, data[4 + size:]
    for digest, (offset, length, ctype) in sorted(json.loads(data[4:4 + size]).items(), key=lambda kv: kv[1][0]):
        if offset != at:
            raise ValueError("a pack with a gap")
        out[digest] = ctype, body[offset:offset + length]
        at += length
    if at != len(body):
        raise ValueError("a pack with bytes no entry names")
    return out


# ---- links -----------------------------------------------------------------------------------------------------------

# ---- the cipher -----------------------------------------------------------------------------------------------------

MAGIC = b"SBE\x01"  # three letters and the format's number
KEY_FILE = "site.cipher"  # in WORK/keys/: a line a key, `<id> <64 hex>`; the last one writes
CipherKey = collections.namedtuple("CipherKey", "id master file nonce")


def cipher_key(ident, master):
    """The key of a line: the file key, which the Worker gets, and the nonce key, which never leaves this machine."""
    file, nonce = (HKDF(hashes.SHA256(), 32, None, f"stage-browser file v1 {what}".encode("ascii")).derive(master) for what in ("enc", "nonce"))
    return CipherKey(ident, master, file, nonce)


ZERO_KEY = cipher_key(1, bytes(32))  # while there is no key file: never deployed


def read_cipher(work):
    """The keys of `WORK/keys/site.cipher`, the one that writes last; ValueError, which quotes nothing, for a bad file."""
    try:
        text = (Path(work) / "keys" / KEY_FILE).read_bytes().decode("ascii")
    except FileNotFoundError:
        return [ZERO_KEY]
    except (OSError, ValueError) as ex:
        raise ValueError(f"WORK/keys/{KEY_FILE} cannot be read ({type(ex).__name__})") from None
    keys = []
    for number, line in enumerate(text.splitlines(), 1):
        m = re.fullmatch("([1-9][0-9]{0,2}) ([0-9a-f]{64})", line)
        if not m or int(m[1]) > 255 or int(m[1]) in [k.id for k in keys] or not int(m[2], 16):
            raise ValueError(f"WORK/keys/{KEY_FILE} line {number}: not an id of 1 to 255, used once, and 64 lower-case hex characters")
        keys.append(cipher_key(int(m[1]), bytes.fromhex(m[2])))
    if not keys:
        raise ValueError(f"WORK/keys/{KEY_FILE} holds no key")
    return keys


def seal(name, plain, key):
    """The stored bytes of the file `name` (its path below the prefix folder)."""
    head = MAGIC + bytes([key.id])
    bound = head + name.encode("ascii")
    nonce = hmac.digest(key.nonce, struct.pack(">H", len(bound)) + bound + plain, "sha256")[:12]
    return head + nonce + AESGCM(key.file).encrypt(nonce, plain, bound)


def unseal(name, stored, keys):
    """The plain bytes of the stored file `name`; ValueError when it is no sealed file, its key is not in `keys`, or it was
    changed or moved."""
    if len(stored) < 33 or stored[:4] != MAGIC:
        raise ValueError("not a sealed file")
    key = next((k for k in keys if k.id == stored[4]), None)
    if key is None:
        raise ValueError(f"sealed with the key {stored[4]}, which is not in WORK/keys/{KEY_FILE}")
    try:
        return AESGCM(key.file).decrypt(stored[5:17], stored[17:], stored[:5] + name.encode("ascii"))
    except InvalidTag:
        raise ValueError("a sealed file that does not open") from None


def only_with_the_key(name, stored, keys):
    """Whether the file stays shut for a wrong key: every key of `keys` with one bit changed."""
    wrong = [k._replace(file=bytes([k.file[0] ^ 1]) + k.file[1:]) for k in keys]
    try:
        unseal(name, stored, wrong)
    except ValueError:
        return True
    return False


LINK = re.compile(r"""\s(href|src|action)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""", re.IGNORECASE)
STYLE_LINK = re.compile(r"""url\(\s*["']?(?!data:)([^"')\s]+)""")
ANCHOR = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.DOTALL)


def resolve(address, target):
    """The address `target` leads to from the page `address`, without its fragment; None for one that leaves the site."""
    target = target.partition("#")[0]
    if not target:
        return address
    if not target.startswith("/") or target.startswith("//"):
        full = urljoin("http://site.invalid" + address, target)
        if not full.startswith("http://site.invalid/"):
            return None
        target = full[len("http://site.invalid"):]
    return target


def links(text, address):
    """[(attribute, address or None)] of every link, source and form of a page."""
    return [(m[1].lower(), resolve(address, html.unescape(m[2] or m[3] or m[4] or ""))) for m in LINK.finditer(text)]


def is_public(address):
    """Whether visitors may read the page `address` without a session: the path is open and the query is only a gender (and
    the page number of a conversation list)."""
    path, _, query = address.partition("?")
    if not any(re.fullmatch(p, path) for p in PUBLIC_PAGES):
        return False
    return all(re.fullmatch("g=[mf]", q) or path.startswith("/lore/talk/") and re.fullmatch("page=[0-9]+", q)
               for q in query.split("&") if q)


def is_public_asset(address):
    return address.startswith(("/static/", "/pic/"))


def publicise(text, address):
    """The public copy of the page: each link to a closed address as plain text, but for the navigation, which stays as it is.
    ValueError for a page whose navigation is not the visitors' (PUBLIC_NAV) or that has another."""
    def anchor(m):
        href = LINK.search(m[1])
        if href is None:
            return m[0]
        to = resolve(address, html.unescape(href[2] or href[3] or href[4] or ""))
        return m[0] if to is not None and is_public(to) else f"<span>{m[2]}</span>"
    nav, bars = PUBLIC_NAV.search(text), len(re.findall(r"<nav\b", text, re.IGNORECASE))
    if nav is None or bars != 1:
        raise ValueError(f"{bars} navigation bars" if bars != 1 else "a navigation bar that is not the visitors'")
    return ANCHOR.sub(anchor, text[:nav.start()]) + nav[0] + ANCHOR.sub(anchor, text[nav.end():])


# ---- the public app --------------------------------------------------------------------------------------------------

class PrivateSource(Exception):
    """Not an AttributeError, so that `getattr(app, name, None)` raises too."""


class PublicApp:
    """What the open pages may read. Any other attribute of the site's App raises, and `used` holds every such use."""

    def __init__(self, db_path, hosted, art_root=None, static_root=None):
        self.used = []
        self.hosted, self.banners = hosted, ()
        self.public = True  # `pages.public`: a sentence or a count about a closed page is left out
        self.art_root = Path(art_root) if art_root else None  # the game's own pictures, for /pic/
        self.static_root = Path(static_root) if static_root else Path(__file__).parent / "static"
        self.glossary_cache = self.lore_links_cache = self.listed_plots_cache = None
        self.db = open_ro(db_path)
        self.db.set_authorizer(self._allow)

    def _allow(self, action, one, two, _db, _trigger):
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION) or action == sqlite3.SQLITE_READ and one in PUBLIC_TABLES:
            return sqlite3.SQLITE_OK
        self.used.append(f"table {one}" if action == sqlite3.SQLITE_READ else f"database action {action}")
        return sqlite3.SQLITE_DENY

    def __getattr__(self, name):
        if name.startswith("__") or "used" not in self.__dict__:
            raise AttributeError(name)
        self.used.append(name)
        raise PrivateSource(name)


def open_ro(path):
    return sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)


# ---- rendering -------------------------------------------------------------------------------------------------------

# `state`: ok, dead (404) or failed; `body`: what is stored (gzip for a pack) or the reason; `sha`: of the body before gzip
Reply = collections.namedtuple("Reply", "public address state type body sha links used")


def date_text(now):
    t = time.gmtime(now)
    return f"{t.tm_mday} {('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')[t.tm_mon - 1]} {t.tm_year}"


class Renderer:
    """Renders addresses with the site's App and the public one."""

    def __init__(self, app, public_app, draw_seconds=DRAW_SECONDS):
        self.app, self.public_app, self.draw_seconds = app, public_app, draw_seconds

    def _get(self, app, address):
        from gamelab.web import server
        if address == NOT_FOUND:
            return 200, *server.route(app, address, {})[1:]
        if address == COPY:
            text = json.dumps(f"Copy of {app.hosted} (UTC).")
            return 200, PACK_TYPES[2], f'document.getElementById("copy").textContent = {text};\n'.encode("utf-8")
        path, _, query = address.partition("?")
        return server.route(app, path, parse_qs(query))

    def _page(self, app, address):
        """The reply once no picture of it is still being drawn; TimeoutError after `draw_seconds`."""
        end = time.monotonic() + self.draw_seconds
        while True:
            status, ctype, body = self._get(app, address)
            if status != 200 or not ctype.startswith("text/html") or b'data-drawing="1"' not in body:
                return status, ctype, body
            if time.monotonic() >= end:
                raise TimeoutError("a picture is still being drawn")
            time.sleep(0.05)

    def __call__(self, public, address):
        app = self.public_app if public else self.app
        before = len(app.used) if public else 0

        def reply(state, ctype=None, body=None, sha=None, found=()):
            return Reply(public, address, state, ctype, body, sha, list(found), app.used[before:] if public else [])
        try:
            if re.search(r"[\x00-\x20\x7f\\]", address) or any(s in (".", "..") for s in json.loads(key_of(address))[0]):
                raise ValueError("an address the URL parser changes")
            status, ctype, body = self._page(app, address)
            if status == 404:
                return reply("dead")
            if status != 200:
                raise ValueError(f"status {status}")
            want = file_type(address)
            if want is not None:
                if ctype != want:
                    raise ValueError(f"type {ctype} for a file of type {want}")
                return reply("ok", ctype, body, hashlib.sha256(body).hexdigest())
            if ctype not in PACK_TYPES:
                raise ValueError(f"type {ctype} in a pack")
            found = []
            if ctype == PACK_TYPES[0]:
                if not body.endswith(END):
                    raise ValueError("a page with another end")
                text = body[:-len(END)].decode("utf-8") + FOOTER + END.decode()
                if public:
                    text = publicise(text, address)
                body, found = text.encode("utf-8"), followed(text, address)
            if ctype == PACK_TYPES[1]:  # its fonts and pictures
                found = dict.fromkeys(resolve(address, m) for m in STYLE_LINK.findall(body.decode("utf-8")))
            return reply("ok", ctype, gzip.compress(body, 9, mtime=0), hashlib.sha256(body).hexdigest(), found)
        except Exception as ex:  # noqa: BLE001 - what is a 500 on the live site is a failure here
            return reply("failed", None, f"{type(ex).__name__}: {ex}")


def followed(text, address):
    return dict.fromkeys(to for attr, to in links(text, address) if attr != "action" and to is not None)


_RENDER = None


def _start(make, spec):
    global _RENDER
    ui.build_no_more()
    _RENDER = make(spec)


def _batch(jobs):
    return [_RENDER(*job) for job in jobs]


@contextlib.contextmanager
def _pool(jobs, start, args):
    """A pool of processes that does not outlive an error or a signal in this one: its processes are ended, not waited for."""
    pool = concurrent.futures.ProcessPoolExecutor(jobs, mp_context=multiprocessing.get_context("spawn"), initializer=start,
                                                  initargs=args)
    try:
        yield pool
    except BaseException:
        for p in list((pool._processes or {}).values()):
            p.terminate()
        pool.shutdown(wait=True, cancel_futures=True)
        raise
    pool.shutdown()


class Previous:
    """The lore replies of the export before this one, by digest. Empty unless its `stamp` is this one's."""

    def __init__(self, out, stamp, keys):
        self.keys = keys
        self.sha, self.folder, self.packs = {}, None, {}
        try:
            state = json.loads((out / "state.json").read_text(encoding="utf-8"))
            if stamp is None or state["lore"] != stamp:
                return
            self.folder = out / "assets" / state["prefix"] / "p"
            with open(out / "addresses.jsonl", encoding="utf-8") as f:
                for kind, address, _type, sha in map(json.loads, f):
                    if is_lore(address):
                        self.sha[digest_of(address, kind == "public")] = sha
        except (OSError, ValueError, KeyError, TypeError):
            self.sha = {}

    def get(self, public, address):
        try:
            digest = digest_of(address, public)
            if digest not in self.sha:
                return None
            name = digest[:3]
            if name not in self.packs:
                self.packs[name] = read_pack(unseal(f"p/{name}.bin", (self.folder / f"{name}.bin").read_bytes(), self.keys))
            ctype, body = self.packs[name][digest]
            raw = gzip.decompress(body)
            if hashlib.sha256(raw).hexdigest() != self.sha[digest]:
                return None
            return Reply(public, address, "ok", ctype, body, self.sha[digest], list(followed(raw.decode("utf-8"), address)), [])
        except (OSError, ValueError, KeyError, EOFError, zlib.error, struct.error):  # damaged: rendered again
            return None


def is_lore(address):
    return re.match(r"/lore(?:[/?]|$)", address) is not None


def lore_stamp(db, banners, commit):
    """What the lore pages are made of: the rows they read, the banners and the code; None for code that is no commit."""
    if commit is None:
        return None
    h = hashlib.sha256(json.dumps([commit, list(banners)]).encode("utf-8"))
    for table in PUBLIC_TABLES:
        for row in db.execute(f"SELECT * FROM {table} ORDER BY 1, 2"):
            h.update(repr(row).encode("utf-8"))
    return h.hexdigest()


def crawl(run, seeds, previous=None, store=lambda reply: None):
    """Render every address reached from `seeds`, wave by wave, and hand each good reply to `store`. `run(jobs)` yields the
    Replies of [(public, address)]. Returns (addresses by (public, digest), dead addresses, [(address, reason)], [private use],
    lore replies used again)."""
    seen, dead, failed, used, again = set(), {}, [], [], 0
    good, wave = {}, []

    def add(public, address):
        try:
            digest = digest_of(address, public)
        except ValueError as ex:
            digest = f"no key {address}"
            if (public, digest) not in seen:
                failed.append((address, f"an address without a key: {ex}"))
                seen.add((public, digest))
            return
        if (public, digest) not in seen:
            seen.add((public, digest))
            wave.append((public, address))
            if not public and is_public(address):
                add(True, address)
    for address in seeds:
        add(False, address)
    while wave:
        jobs, wave[:] = sorted(wave), []
        old = [r for r in (previous.get(*job) for job in jobs if is_lore(job[1])) if r] if previous and previous.sha else []
        again += len(old)
        have = {(r.public, r.address) for r in old}
        for source in (old, run([job for job in jobs if job not in have])):
            for reply in source:
                used += [(reply.address, name) for name in reply.used]
                if reply.state == "dead":
                    dead[reply.address] = True
                elif reply.state == "failed":
                    failed.append((reply.address, reply.body))
                else:
                    good[reply.public, digest_of(reply.address, reply.public)] = reply.address
                    store(reply)
                    for to in reply.links:
                        if not reply.public:
                            if to != DEVICE:
                                add(False, to)
                        elif is_public_asset(to):  # an open page is added by its full copy
                            add(True, to)
    return good, list(dead), failed, used, again


def titles(db, digests):
    """(document, addresses not in the copy) of `/search/titles.json`: the title of each document of the search index. The index
    names a lore page without the gender; the site's links name it."""
    from gamelab.web import search, search_pages
    rows, left = [], {}
    if search.built(db):
        for kind, url, title in db.execute("SELECT kind, url, title FROM search ORDER BY rowid"):
            page, mark, part = url.partition("#")
            male = page + ("&" if "?" in page else "?") + "g=m" + mark + part
            there = next((u for u in (url, male) if digest_of(u) in digests), None)
            if there:
                rows.append([kind, there, title + search_pages.variant_note(url)])
            else:
                left[(male if is_lore(url) and "g=" not in url else url).partition("#")[0]] = True
    return {"kinds": search_pages.LABELS, "rows": rows}, list(left)


# ---- the check -------------------------------------------------------------------------------------------------------

class CannotCheck(Exception):
    """The snapshot cannot be searched, so it must not be published. The message quotes no value."""


# In WORK/keys/, but no keys: the account's game numbers, which the site shows, and the personal list, read as patterns
NOT_KEYS = ("account-seeds.txt", "account-values.txt", "account-values.allow", "reply-values.txt", "personal.list",
            "personal.list.seen", "personal.candidates", "hosting.allow")
MIN_KEY = 8  # shorter would match ordinary text by chance (scripts/check_no_game_data.py secret_keys)


def key_forms(values):
    """Each value of MIN_KEY bytes or more as it is, in hex and in base64, in lower case."""
    out = set()
    for value in values:
        if len(value) >= MIN_KEY:
            b64 = base64.b64encode(value).rstrip(b"=")
            out |= {value.lower(), value.hex().encode(), b64.lower(), b64.translate(bytes.maketrans(b"+/", b"-_")).lower()}
    return out


def key_values(folder, derived=()):
    """Every form of every key: the content of each key file, each of its lines and the values `derived` from them, as written,
    in hex and in base64."""
    values = set()
    try:
        files = sorted(p for p in Path(folder).rglob("*") if not p.is_dir() and p.name not in NOT_KEYS)
        for path in files:
            data = path.read_bytes().strip()
            values |= {data, *(line.strip() for line in data.splitlines())}
    except OSError as ex:
        raise CannotCheck(f"a key file cannot be read ({type(ex).__name__})") from None
    if not any(len(value) >= MIN_KEY for value in values):
        raise CannotCheck("there is no key file to search for")
    return sorted(key_forms(values.union(derived)))


def load_patterns(work):
    """The patterns of the local personal list, by the rules of scripts/check_personal.py."""
    spec = importlib.util.spec_from_file_location("check_personal", REPO_ROOT / "scripts" / "check_personal.py")
    cp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cp)
    cp.work_folder = lambda: str(work)  # not GAMELAB_WORK_DIR, which may name the hot-update folder, without keys
    try:
        patterns, _ = cp.load_list()
        trouble = cp.list_trouble(patterns) if patterns else "no usable local personal list"
    except (cp.ListError, OSError) as ex:
        raise CannotCheck(f"the local personal list: {ex if isinstance(ex, cp.ListError) else type(ex).__name__}") from None
    if trouble:
        raise CannotCheck(trouble)
    return patterns


def _visible(text):
    """`check_personal.visible`, fast enough for every page."""
    if text.isascii():
        return text
    for c in set(text):
        if unicodedata.category(c) == "Cf":
            text = text.replace(c, "")
    return unicodedata.normalize("NFKC", text)


def allow_digest(entry, text):
    """What `WORK/keys/hosting.allow` holds for the page text `text` (between two tags, entities decoded, without the spaces around it) that `entry` hits."""
    return hashlib.sha256(json.dumps([entry.rx.pattern, text], ensure_ascii=False).encode("utf-8")).hexdigest()


def load_allowed(work, patterns, table):
    """The texts of `WORK/keys/hosting.allow` (`DIGEST REASON` a line), looked up in the language table `table`. A line whose
    text is not a whole entry of the table, or not one its list entry hits, raises CannotCheck. No file: none."""
    try:
        lines = (Path(work) / "keys" / "hosting.allow").read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return frozenset()
    except (OSError, ValueError) as ex:
        raise CannotCheck(f"hosting.allow cannot be read ({type(ex).__name__})") from None
    wanted = {}
    for number, line in enumerate(lines, 1):
        if line.strip():
            m = re.fullmatch(r"([0-9a-f]{64}) +\S.*", line.strip())
            if not m:
                raise CannotCheck(f"hosting.allow line {number}: not a digest and a reason")
            wanted[m[1]] = number
    if not wanted:
        return frozenset()
    try:
        from gamelab import names
        values = set(((names.load_table(table) if table else None) or {}).values())
    except (OSError, ValueError) as ex:
        raise CannotCheck(f"the language table cannot be read ({type(ex).__name__})") from None
    out, folded = set(), {value: value.casefold() for value in values}
    every = "\n".join(folded.values())
    for p in patterns:
        if p.fold and p.sample.casefold() not in every:
            continue
        for value, low in folded.items():
            if p.rx.search(low if p.fold else value) and wanted.pop(allow_digest(p, value), None):
                out.add(value)
    if wanted:
        raise CannotCheck(f"hosting.allow line {min(wanted.values())}: its text is not in the game's language table")
    return frozenset(out)


NUMBER = re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+(?![0-9])(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?")


def inside_longer(text, start, end):
    """Whether the number at `start`:`end` is only a part of the number that is written there. A comma joins thousands only, so
    the numbers of a list stay apart."""
    first = start
    while first and (text[first - 1] in "0123456789.,"):
        first -= 1
    return any(m.start() <= start and end <= m.end() and m.end() - m.start() > end - start for m in NUMBER.finditer(text, first, end + 40))


WORD = re.compile(r"""[^\s<>"'=/;,()]+""")


# An expression for a plain word with no letter or digit beside it: a match is inside one WORD and its neighbours decide it
WHOLE_WORD = re.compile(r"\(\?<!\[([0-9A-Za-z-]+)\]\)[0-9A-Za-z]+\(\?!\[\1\]\)")


class Needles:
    def __init__(self, work, table=None, allowed=None):
        try:
            self.cipher = read_cipher(work)
        except ValueError as ex:
            raise CannotCheck(str(ex)) from None
        secret = [v for k in self.cipher if k is not ZERO_KEY for v in (k.master, k.master.hex().encode(), k.file, k.nonce)]
        self.keys = key_values(Path(work) / "keys", secret)
        self.patterns = load_patterns(work)
        self.allowed = load_allowed(work, self.patterns, table) if allowed is None else allowed
        self.whole = {p.id for p in self.patterns if not p.fold and WHOLE_WORD.fullmatch(p.rx.pattern)}
        self.decimals = {p.id for p in self.patterns if p.fold and re.fullmatch(r"[0-9]+\.[0-9]+", p.sample)}
        self.words = {p.id for p in self.patterns if p.fold and WORD.fullmatch(p.sample.casefold())}

    def in_bytes(self, data):
        low = data.lower()
        return {"a key"} if any(k in low for k in self.keys) else set()

    def in_page(self, data, address):
        """(what the reply at `address` holds, the rules that cleared something in it). An `address` of None is unknown."""
        every = self.in_text(data)
        path = (address or "").partition("?")[0]
        if not every or address is None:
            return every, set()
        if is_public(address):
            parts = re.split("(<[^>]*>)", data.decode("utf-8", "replace"))
            parts[::2] = ["\n" if html.unescape(t).strip(" ") in self.allowed else t for t in parts[::2]]
            left, rule = self.in_text("".join(parts).encode("utf-8")) | self.in_bytes(data), "game text"
        elif any(re.fullmatch(p, path) for p in GAME_PAGES):
            left, rule = self.in_text(data, longer=True), "number"
        else:
            return every, set()
        return left, {rule} if every - left else set()

    def in_text(self, data, longer=False):
        """What the bytes of a text hold, as written and with entities and percent escapes decoded. `longer`: a listed decimal
        inside a longer number does not count."""
        found = self.in_bytes(data)
        text = data.decode("utf-8", "replace")
        plain = unquote(html.unescape(text), errors="replace")
        if plain != text:
            found |= self.in_bytes(plain.encode("utf-8", "replace"))
        forms = {text, plain, _visible(plain)}
        words = " ".join(set().union(*(WORD.findall(form) for form in forms)))  # each word once: pages repeat themselves
        low = words.casefold()
        folded = {}
        for p in self.patterns:
            if p.id in self.words and p.sample.casefold() not in low or p.id in self.whole and not p.rx.search(words):
                continue  # a listed word is inside one word of the text
            for form in forms:
                if p.fold:
                    if form not in folded:
                        folded[form] = form.casefold()
                    form = folded[form]
                    if p.sample.casefold() not in form:
                        continue  # its expression matches only where the listed string is
                numeric = longer and p.id in self.decimals
                if any((p.keep is None or p.keep(m)) and not (numeric and inside_longer(form, *m.span())) for m in p.rx.finditer(form)):
                    found.add(f"personal pattern [{p.id}]")
        return found

    def in_picture(self, data):
        """A key anywhere in the file, a pattern in what is not pixels: chance would find short words in compressed pixels."""
        return self.in_bytes(data).union(*(self.in_text(part) for part in picture_texts(data)))


def picture_texts(data):
    """The parts of a PNG or WebP file that are not pixels, uncompressed; ValueError for a file of another structure."""
    out = []
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        at, kind = 8, None
        while kind != b"IEND":
            size, kind = struct.unpack(">I4s", data[at:at + 8])
            body = data[at + 8:at + 8 + size]
            if len(body) != size or len(data) < at + 12 + size:
                raise ValueError("a cut PNG")
            at += 12 + size
            if kind == b"IDAT":
                continue
            out.append(body)
            if kind in (b"zTXt", b"iCCP") or kind == b"iTXt" and body.partition(b"\0")[2][:1] == b"\1":
                rest = body.partition(b"\0")[2]
                rest = rest[1:] if kind != b"iTXt" else rest[2:].split(b"\0", 2)[2]
                out.append(zlib.decompress(rest))
        out.append(data[at:])
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        end = 8 + struct.unpack("<I", data[4:8])[0]
        at = 12
        while at < end:
            kind, size = struct.unpack("<4sI", data[at:at + 8])
            if at + 8 + size > len(data):
                raise ValueError("a cut WebP")
            if kind not in (b"VP8 ", b"VP8L", b"ALPH"):
                out.append(data[at + 8:at + 8 + size])
            at += 8 + size + size % 2
        out.append(data[at:])
    else:
        raise ValueError("neither PNG nor WebP")
    return [part for part in out if part]


def closed_links(text, address, public):
    """The links of a stored public page that lead to an address visitors cannot read, and any script or form but the one script
    of `FOOTER`; `public` holds the public digests."""
    tags = re.findall(r"<(?:script|form|iframe|object|embed)\b[^>]*>", text, re.IGNORECASE)
    out = [] if tags == [re.search("<script[^>]*>", FOOTER)[0]] else ["another script or form"]
    for attr, to in links(text, address):
        if to == "/" and attr == "href" or to is not None and attr == "href" and is_public(to):
            continue
        if to is None or attr == "action" or not is_public_asset(to) or digest_of(to, True) not in public:
            out.append(to)
    return out


_NEEDLES = None


def _start_check(work, table=None, allowed=None):
    global _NEEDLES
    _NEEDLES = Needles(work, table, allowed)


def _check_files(paths, public, full):
    """[(file name, digest of the reply or file name, what)], [(public page, closed address)], [(digest, rule that cleared a
    hit)], files read, files that open only with the key. `public` and `full`: {digest: address}."""
    hits, closed, cleared, shut = [], [], [], 0
    for path in paths:
        try:
            name, stored = f"{path.parent.name}/{path.name}", Path(path).read_bytes()
            data = unseal(name, stored, _NEEDLES.cipher)
            shut += only_with_the_key(name, stored, _NEEDLES.cipher)
            if path.parent.name == "f":
                hits.append((path.name, path.name, _NEEDLES.in_picture(data)))
                continue
            entries = read_pack(data)
            raw = {d: gzip.decompress(body) for d, (_, body) in entries.items()}
            head = data[4:4 + struct.unpack(">I", data[:4])[0]]
            found = _NEEDLES.in_bytes(data)  # the packed bytes too
            if found or _NEEDLES.in_text(b"\n".join([head, *raw.values()])):  # together first: most packs hold nothing
                seen = False
                for d, body in raw.items():
                    left, rules = _NEEDLES.in_page(body, public.get(d) or full.get(d))
                    hits.append((path.name, d, left))
                    cleared += [(d, rule) for rule in rules]
                    seen = seen or left or rules
                hits.append((path.name, path.name, found | _NEEDLES.in_text(head) or (set() if seen else {"a hit of no single reply"})))
            for d, body in raw.items():
                if d in public and entries[d][0] == PACK_TYPES[0]:
                    closed += [(public[d], to) for to in closed_links(body.decode("utf-8"), public[d], public)]
        except (OSError, ValueError, TypeError, IndexError, EOFError, zlib.error, struct.error) as ex:
            raise CannotCheck(f"{path.name} cannot be read ({type(ex).__name__})") from None
    return [h for h in hits if h[2]], closed, cleared, len(paths), shut


Checked = collections.namedtuple("Checked", "files held hits closed cleared shut")


def check(folder, work, public, jobs=0, full=None, table=None):
    """Search every file below `folder` (the snapshot with its prefix folder). `public` and `full` are {digest: address} of the
    two copies, `table` the language table of the cache. Raises CannotCheck rather than leave a file out."""
    files = sorted(p for p in Path(folder).rglob("*") if not p.is_dir())
    if not files:
        raise CannotCheck("the snapshot holds no file")
    for p in files:
        parts = p.relative_to(folder).parts
        if p.is_symlink() or len(parts) != 3 or not re.fullmatch("[0-9a-f]{32}", parts[0]) or not re.fullmatch(
                r"p/[0-9a-f]{3}\.bin|f/[0-9a-f]{64}", "/".join(parts[1:])):
            raise CannotCheck(f"a file the format does not have: {'/'.join(parts[1:])}")
    batches = [files[i:i + PART] for i in range(0, len(files), PART)]
    hits, closed, cleared, full = [], [], [], full or {}
    if jobs:
        try:
            _start_check(work, table)  # here first: a worker that cannot start says nothing of why
            with _pool(jobs, _start_check, (work, None, _NEEDLES.allowed)) as pool:
                done = list(pool.map(_check_files, batches, [public] * len(batches), [full] * len(batches)))
        except concurrent.futures.BrokenExecutor:
            raise CannotCheck("a checking process stopped") from None
    else:
        _start_check(work, table)
        done = [_check_files(b, public, full) for b in batches]
    if sum(part[3] for part in done) != len(files):
        raise CannotCheck("a part of the files was not read")
    for h, c, r, _, _ in done:
        hits += h
        closed += c
        cleared += r
    return Checked(len(files), len({h[0] for h in hits}), hits, closed, cleared, sum(part[4] for part in done))


# ---- the whole export ------------------------------------------------------------------------------------------------

def read_prefix(work):
    """The folder name of the snapshot; ValueError for a file that holds no such name."""
    try:
        text = (Path(work) / "keys" / "site.prefix").read_text(encoding="ascii").strip()
    except FileNotFoundError:
        return NO_PREFIX
    if not re.fullmatch("[0-9a-f]{32}", text):
        raise ValueError("WORK/keys/site.prefix is not 32 lower-case hex characters")
    return text


def deployable(work, out):
    """The folder of assets that may be uploaded; ValueError for any other state. The caller is `tools.web publish`. An export
    made without `WORK/keys/site.prefix` or without a key is refused, whatever the files say now: each file must open."""
    prefix, assets, keys = read_prefix(work), Path(out) / "assets", read_cipher(work)
    if prefix == NO_PREFIX:
        raise ValueError("no folder name for the hosted copy: WORK/keys/site.prefix is missing or all zeros")
    if keys == [ZERO_KEY]:
        raise ValueError(f"no key for the hosted copy: WORK/keys/{KEY_FILE} is missing")
    try:
        made = json.loads((Path(out) / "state.json").read_text(encoding="utf-8"))["prefix"]
        folders = sorted(p.name for p in assets.iterdir())
    except (OSError, ValueError, KeyError, TypeError) as ex:
        raise ValueError(f"no finished export in {out} ({type(ex).__name__})") from None
    if made != prefix or folders != [prefix]:
        raise ValueError("the export was made under another folder name: export again")
    for path in (assets / prefix).rglob("*"):
        if not path.is_dir():
            try:
                unseal(path.relative_to(assets / prefix).as_posix(), path.read_bytes(), keys)
            except (OSError, ValueError) as ex:
                raise ValueError(f"a stored file cannot be opened, export again: {ex if isinstance(ex, ValueError) else type(ex).__name__}") from None
    return assets


def seed_cards(source, target):
    """Take over the pictures the live site has drawn (a hard link each, else a copy), so the export draws only new ones and
    writes nothing in the live site's folder. The index of old pictures is left out: nothing is deleted while pages render."""
    for old in Path(target).glob("*/_index.json"):
        old.unlink()
    for path in Path(source).glob("*/*.webp"):
        to = Path(target) / path.parent.name / path.name
        if path.is_symlink() or to.exists():
            continue
        to.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(path, to)
        except FileNotFoundError:  # the live site has just replaced it
            continue
        except OSError:
            shutil.copyfile(path, to)


def prune_cards(target, addresses):
    keep = {tuple(a.split("/")[-2:]) for a in addresses if a.startswith("/modes-card/")}
    keep |= {("_stage", a.split("/")[-1]) for a in addresses if a.startswith("/stage-card/")}
    for path in Path(target).glob("*/*.webp"):
        if (path.parent.name, path.name) not in keep:
            path.unlink()


def seeds(db):
    out = ["/", SEARCH, NOT_FOUND]
    for hero, doc in db.execute("SELECT id, json FROM heroes ORDER BY id"):
        out += [f"/hero/{hero}?q={q}" for q in range(1, int(json.loads(doc)["max_quality"]) + 1)]
    return out


def export(make, spec, db, out, work, jobs=0, commit=None, banners=(), say=print, note=print, limits=(MAX_FILES, MAX_FILE)):
    """Write the hosted copy to `out`/assets and say what it holds in five lines; the exit code. `make(spec)` gives a
    Renderer, in each of `jobs` processes (0: in this one). `out` keeps the copy of the last export that passed."""
    began = time.monotonic()
    ui.built()  # once, here: the processes only read it (`_start`)
    out = ensure_outside_repo(out)
    prefix, keys, new = read_prefix(work), read_cipher(work), out / "assets.new"
    shutil.rmtree(new, ignore_errors=True)
    root = new / prefix
    (root / "f").mkdir(parents=True)
    (root / "p").mkdir()
    packs, index = collections.defaultdict(dict), []

    def write(name, plain):
        (root / name).write_bytes(seal(name, plain, keys[-1]))

    def store(reply):
        digest = digest_of(reply.address, reply.public)
        index.append(["public" if reply.public else "full", reply.address, reply.type, reply.sha])
        if file_type(reply.address):
            write(f"f/{digest}", reply.body)
        else:
            packs[digest[:3]][digest] = reply.type, reply.body
    stamp = lore_stamp(db, banners, commit)
    previous = Previous(out, stamp, keys)
    if jobs:
        with _pool(jobs, _start, (make, spec)) as pool:
            def run(todo):
                for part in pool.map(_batch, [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]):
                    yield from part
            good, dead, failed, used, again = crawl(run, seeds(db), previous, store)
    else:
        render = make(spec)
        good, dead, failed, used, again = crawl(lambda todo: (render(*job) for job in todo), seeds(db), previous, store)
    full = {d for p, d in good if not p}
    doc, left = titles(db, full)
    body = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    store(Reply(False, TITLES, "ok", PACK_TYPES[3], gzip.compress(body, 9, mtime=0), hashlib.sha256(body).hexdigest(), [], []))
    good[False, digest_of(TITLES)] = TITLES
    for n in range(4096):
        write(f"p/{n:03x}.bin", pack_bytes(packs[f"{n:03x}"]))
    rendered = time.monotonic()
    files = [p for p in root.rglob("*") if p.is_file()]
    sizes = {p: p.stat().st_size for p in files}
    big = max(sizes, key=sizes.get)
    ok = not failed and not used and not left and len(files) <= limits[0] and sizes[big] <= limits[1]
    say(f"export: {len(good)} replies stored ({again} lore replies used again), {len(failed)} failed, "
        f"{len(dead)} links to a page that does not exist")
    say(f"files: {len(files)} (limit {limits[0]}), {sum(sizes.values()) / 2**20:.1f} MiB; largest {sizes[big] / 2**20:.2f} MiB "
        f"(limit {limits[1] / 2**20:g}), {'picture' if big.parent.name == 'f' else 'pack'} {big.name[:16]}")
    for title, rows in (("failed", [f"{a}: {why}" for a, why in failed]), ("does not exist", dead),
                        ("private source", [f"{a}: {name}" for a, name in used])):
        for row in rows[:10]:
            note(f"  {title}: {row}")
        if len(rows) > 10:
            note(f"  {title}: and {len(rows) - 10} more")
    large = sum(size > limits[1] for size in sizes.values())
    if large:
        note(f"  files over the limit of {limits[1]} bytes: {large}")
    if left:
        note(f"  search titles without a page: {len(left)}, first {left[0]}")
    public = {d: a for (p, d), a in good.items() if p}
    try:
        row = db.execute("SELECT value FROM meta WHERE key='language'").fetchone()
        got = check(new, work, public, jobs, {d: a for (p, d), a in good.items() if not p}, row and row[0])
        where = {d: a for (_, d), a in good.items()}
        for _, name, what in got.hits[:10]:
            address = where.get(name, "")
            shown = address if address and not _NEEDLES.in_text(address.encode("utf-8")) else name[:16]
            note(f"  held: {shown}: {', '.join(sorted(what))}")
        kinds = collections.Counter(("public" if d in public else "full", re.match("/[a-z]*(?:/[a-z]+)?", where[d])[0], rule)
                                    for d, rule in got.cleared)
        for (kind, page, rule), n in sorted(kinds.items()):
            note(f"  cleared by the {rule} rule: {n} {kind} replies of {page}")
        for address, to in got.closed[:10]:
            note(f"  closed link: {address} to {to}")
        zero = " (all zeros: this copy cannot be published)" if keys == [ZERO_KEY] else ""
        say(f"snapshot: {got.files} files, {got.shut} of {got.files} open only with the key{zero}, {got.held} hold a key or a personal pattern")
        pages = sum(is_public(a) for a in public.values())
        say(f"public: {pages} pages, {len(public) - pages} pictures and static files; {len(used)} private sources used; "
            f"{len(got.closed)} links to a closed address")
        ok = ok and not got.held and not got.closed and got.shut == got.files
    except CannotCheck as ex:
        say(f"snapshot: NOT CHECKED: {ex}")
        ok = False
    if ok:
        shutil.rmtree(out / "assets", ignore_errors=True)
        os.replace(new, out / "assets")
        with open(out / "addresses.jsonl", "w", encoding="utf-8", newline="\n") as f:
            f.writelines(json.dumps(row) + "\n" for row in sorted(index))
        with open(out / "state.json", "w", encoding="utf-8", newline="\n") as f:
            json.dump({"prefix": prefix, "lore": stamp}, f)
        prune_cards(out / "cards", good.values())
    else:
        shutil.rmtree(new, ignore_errors=True)
    say(f"time: {rendered - began:.0f} s to render, {time.monotonic() - rendered:.0f} s to check" + ("" if ok else "; NOT WRITTEN"))
    return 0 if ok else 1


def site_apps(spec):
    """The Renderer over the copy of the cache at `spec["db"]`: the App as `tools.web serve` builds it, without jobs and
    without the roster refresher, and with its own picture folder; and the public app beside it."""
    from gamelab.web import battle_facts, mode_cards, server
    from gamelab.web.data import Site
    db = open_ro(spec["db"])
    site = Site.from_work(db)
    site.ttl = float("inf")  # one listing of the saved results for the whole copy
    app = server.App(db, site, site.share_dir, art_root=spec["art"], modes_root=spec["modes"])
    app.hosted = spec["hosted"]
    app.modes_now = app.ladder_now = spec["now"]
    app.cards_root = Path(spec["cards"])
    # the stored battles' answers as `serve` left them: with no store to ask, nothing is looked up or written (`tools.web cards`)
    app.facts = battle_facts.Facts(mode_cards.tables_path(app).parent / battle_facts.FILE, os.devnull)
    app.ladder_root, app.push_root, app.today_root, app.upgrades_root = (Path(spec[k]) for k in ("ladder", "push", "today", "upgrades"))
    return Renderer(app, PublicApp(spec["db"], spec["hosted"], art_root=spec["art"]))
