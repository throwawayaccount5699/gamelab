"""Uploading the hosted copy and running its gate from this machine (WEB-15): `tools.web publish`, `gate`, `probe` and
`takedown`.

Why a module of its own: every value that must not get out passes through here - the folder's name, the keys of the stored files,
the domain, the account and the token. The rules:

- Nothing is uploaded that `export.deployable` refuses (no folder name, no key, a file that does not open).
- Wrangler never writes to the terminal. Its two streams are captured, and one log is kept in which every such value and every
  name of a stored file is replaced (`Settings.scrub`). It names files and prints the Worker's variables (READ IN CODE,
  cloudflare/workers-sdk at wrangler@4.177.0: helpers/assets.ts, print-bindings.ts), and its own log file holds every message
  whatever the level (wrangler/src/logger.ts), so that one is off, pointed into the work folder and removed.
- The keys reach wrangler on standard input (`--secrets-file /dev/stdin`, deploy-helpers/src/deploy/helpers/parse-bulk-input.ts):
  never in an argument, in the environment or on disk. The token is in the environment, in the one variable wrangler reads. It
  comes from the token store (gamelab/vault.py), whose passphrase the maintainer types once for each command.
- Wrangler is the one of hosting/wrangler, installed by `npm ci` from the committed lockfile and started by its path: nothing is
  fetched at the moment the token is handed over.
- Only our own Worker: a config with another name is refused. A token for Workers covers every Worker of the account.
- A statement for the database is built from hex text and whole numbers only.
"""
import collections
import contextlib
import datetime
import functools
import hashlib
import http.client
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import time
from pathlib import Path

from gamelab import vault
from gamelab.paths import REPO_ROOT, ensure_outside_repo
from gamelab.web import export

HOSTING = REPO_ROOT / "hosting"
INSTALL = "npm ci --ignore-scripts --prefix hosting/{}"
TAKEDOWN = ".venv/bin/python -m tools.web takedown"
WORKER, DATABASE = "stage-browser", "stage-browser-gate"
CONFIG, LOG, PUBLISHED = "wrangler.jsonc", "publish.log", "published.json"  # all in WORK/hosting/
LOG_FOLDER, CACHE_FOLDER = "wrangler-logs", "wrangler-cache"

# What each file of WORK/keys/ must hold
FILES = {
    "host": ("site.host", r"[a-z0-9-]+(?:\.[a-z0-9-]+)+"),
    "account": ("cloudflare.account", "[0-9a-f]{32}"),
    "database": ("cloudflare.database", "[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"),
}
CODE_LETTERS, CODE_SECS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789", 600  # no I, L, O, 0 or 1


class PublishError(Exception):
    """What stops a command. `code` is its exit code; the message quotes no value."""

    def __init__(self, text, code=1):
        super().__init__(text)
        self.code = code


# ---- the values of WORK/keys/ ----------------------------------------------------------------------------------------

def setting(work, what):
    name, form = FILES[what]
    try:
        text = (Path(work) / "keys" / name).read_text(encoding="ascii").strip()
    except FileNotFoundError:
        raise PublishError(f"WORK/keys/{name} is missing", 2) from None
    except (OSError, ValueError) as ex:
        raise PublishError(f"WORK/keys/{name} cannot be read ({type(ex).__name__})", 2) from None
    if not re.fullmatch(form, text):
        raise PublishError(f"WORK/keys/{name} does not hold what it should", 2)
    return text


def has_token():
    """PublishError when the store has no token of Cloudflare; asks nothing."""
    try:
        if vault.CLOUDFLARE not in vault.names():
            raise PublishError("no token of Cloudflare is stored: the maintainer runs scripts/vault.py put cloudflare", 2)
        vault.read(vault.CLOUDFLARE)
    except vault.Refused as ex:
        raise PublishError(str(ex), 5) from None


@functools.cache
def stored_token():
    """The token of Cloudflare, for the passphrase typed now; the later calls of this process get the same one unasked."""
    try:
        token = vault.token(vault.CLOUDFLARE)
    except vault.Refused as ex:
        raise PublishError(str(ex), 5) from None
    if not token:
        raise PublishError("wrong passphrase, or the stored token of Cloudflare was changed", 5)
    if not re.fullmatch("[A-Za-z0-9_-]{20,}", token):
        raise PublishError("what is stored as cloudflare does not have the form of a token of Cloudflare", 2)
    return token


class Settings:
    """What a call of wrangler needs, and the removal of it from what wrangler says."""

    quotable = True  # every value that wrangler could repeat is known, so its scrubbed last line may be printed
    token = property(lambda self: stored_token())

    def __init__(self, work, hosting=None):
        self.work, self.out = Path(work), ensure_outside_repo(Path(work) / "hosting")
        self.host, self.account, self.database = (setting(work, w) for w in ("host", "account", "database"))
        has_token()
        try:
            self.prefix = export.read_prefix(work)
            self.keys = export.read_cipher(work)
        except ValueError as ex:
            raise PublishError(str(ex), 2) from None
        self.hosting = Path(hosting or HOSTING)
        self.wrangler = installed(self.hosting / "wrangler")

    def scrub(self, text):
        text = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", text)  # a colour inside a name would hide it
        for value, word in ((self.host, "DOMAIN"), (self.token, "TOKEN"), (self.database, "DATABASE"), (str(Path.home()), "HOME")):
            if value:
                text = re.sub(re.escape(value), word, text, flags=re.IGNORECASE)
        for form in export.key_forms(v for k in self.keys for v in (k.master, k.file, k.nonce)):
            text = re.sub(re.escape(form.decode("latin-1")), "KEY", text, flags=re.IGNORECASE)
        text = re.sub(r"\b[pf]/[0-9a-f]+(?:\.bin)?", "FILE", text, flags=re.IGNORECASE)
        # the folder, the account, a digest, and any part of one that wrangler has cut
        return re.sub(r"[0-9a-f]{8,}", "HEX", text, flags=re.IGNORECASE)


class Emergency(Settings):
    """What a takedown needs: the account, the token and wrangler. The rest only cleans the log, as far as it can be read: a
    damaged file must not keep the site up."""

    def __init__(self, work, hosting=None):  # not Settings.__init__, which refuses without all of them
        self.work, self.out = Path(work), ensure_outside_repo(Path(work) / "hosting")
        self.account = setting(work, "account")
        has_token()
        self.hosting = Path(hosting or HOSTING)
        self.wrangler = installed(self.hosting / "wrangler", locked=False)
        self.host = self.database = None
        self.keys = []
        with contextlib.suppress(PublishError):
            self.host = setting(work, "host")
        with contextlib.suppress(PublishError):
            self.database = setting(work, "database")
        with contextlib.suppress(ValueError):
            self.keys = export.read_cipher(work)
        self.quotable = self.host is not None and self.database is not None

    def config(self, **more):
        self.out.mkdir(parents=True, exist_ok=True)
        write_private(self.out / CONFIG, json.dumps({"name": WORKER, "account_id": self.account, **more}) + "\n")


def installed(folder, locked=True):
    """The path of the pinned wrangler in `folder`; PublishError when it is missing or of another version, or, with `locked`,
    has no lockfile."""
    program = folder / "node_modules" / ".bin" / "wrangler"
    if locked and not (folder / "package-lock.json").is_file():
        raise PublishError("hosting/wrangler/package-lock.json is missing: wrangler is started only as locked there", 2)
    try:
        want = json.loads((folder / "package.json").read_text(encoding="utf-8"))["dependencies"]["wrangler"]
        got = json.loads((folder / "node_modules" / "wrangler" / "package.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError, TypeError):
        want = got = None
    if got is None or got != want or not program.is_file():
        raise PublishError(f"wrangler is not installed as hosting/wrangler pins it: run `{INSTALL.format('wrangler')}`", 2)
    return str(program.absolute())


def write_private(path, text):
    """Replace `path` as a whole; readable by this user only from its first byte."""
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.unlink(missing_ok=True)
    try:
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def write_keys(work, keys):
    write_private(Path(work) / "keys" / export.KEY_FILE, "".join(f"{k.id} {k.master.hex()}\n" for k in keys))


def add_key(work):
    """A new last key; the first one when there is no key file. Returns its id."""
    keys = [k for k in export.read_cipher(work) if k is not export.ZERO_KEY]
    ident = max((k.id for k in keys), default=0) + 1
    if ident > 255:
        raise PublishError(f"WORK/keys/{export.KEY_FILE} has no id left below 256: run `publish --forget-old-keys`, then number the key 1 by hand", 2)
    write_keys(work, [*keys, export.cipher_key(ident, secrets.token_bytes(32))])
    return ident


# ---- wrangler --------------------------------------------------------------------------------------------------------

Ran = collections.namedtuple("Ran", "code out err")


def run(argv, stdin, env, cwd):
    """The one place that starts a program. It is ended with everything it started when this process is interrupted."""
    child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd,
                             start_new_session=True)
    try:
        out, err = child.communicate(stdin)
    except BaseException:
        with contextlib.suppress(OSError):
            os.killpg(child.pid, signal.SIGKILL)
        child.communicate()
        raise
    return Ran(child.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"))


def environment(token, level):
    """The child's whole environment: what node needs, the token, and what keeps wrangler from writing or sending."""
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS") if k in os.environ}
    return {**env, "CLOUDFLARE_API_TOKEN": token, "CI": "true", "FORCE_COLOR": "0", "NO_COLOR": "1", "WRANGLER_LOG": level,
            "WRANGLER_WRITE_LOGS": "false", "WRANGLER_LOG_PATH": LOG_FOLDER, "WRANGLER_CACHE_DIR": CACHE_FOLDER,
            "WRANGLER_LOG_SANITIZE": "true", "WRANGLER_SEND_METRICS": "false", "WRANGLER_SEND_ERROR_REPORTS": "false"}


def wrangler(s, arguments, stdin=b"", level="error", runner=run):
    """Run wrangler in WORK/hosting/ with our config; what it said goes, scrubbed, to one log. PublishError when it fails."""
    argv, env = [s.wrangler, *arguments, "--config", CONFIG], environment(s.token, level)
    if not shutil.which("node", path=env.get("PATH", "")):  # wrangler is a script of node
        raise PublishError("node cannot be found: is it installed?", 2)
    try:
        got = runner(argv, stdin, env, s.out)
    except OSError as ex:
        raise PublishError(f"wrangler cannot be started ({type(ex).__name__})", 2) from None
    finally:
        for name in (LOG_FOLDER, CACHE_FOLDER, ".wrangler"):
            shutil.rmtree(s.out / name, ignore_errors=True)
    said = s.scrub(f"{got.out}\n{got.err}")
    write_private(s.out / LOG, f"wrangler {arguments[0]}: exit {got.code}\n{said}")
    if got.code and not s.quotable:
        raise PublishError(f"wrangler ended with {got.code} (more in WORK/hosting/{LOG}, where the domain or the database's id may stand)")
    if got.code:
        lines = [line.strip() for line in said.splitlines() if line.strip()]
        raise PublishError(f"wrangler ended with {got.code}: {lines[-1] if lines else 'it said nothing'} (more in WORK/hosting/{LOG})")
    return got


def read_jsonc(text):
    """The document of JSON with `//` comments."""
    return json.loads(re.sub(r'("(?:[^"\\]|\\.)*")|//[^\n]*', lambda m: m[1] or "", text))


def write_config(s, library=True):
    """WORK/hosting/wrangler.jsonc from the template. It holds the folder's name, so only this user can read it. `library`:
    the Worker's own library must be installed, which only an upload needs."""
    hosting = s.hosting
    values = {"ACCOUNT_ID": s.account, "DATABASE_ID": s.database, "SITE_HOST": s.host, "ASSET_PREFIX": s.prefix,
              "REPOSITORY": str(hosting.parent)}
    try:
        doc = read_jsonc((hosting / "wrangler.template.jsonc").read_text(encoding="utf-8"))
    except (OSError, ValueError) as ex:
        raise PublishError(f"hosting/wrangler.template.jsonc cannot be read ({type(ex).__name__})", 2) from None

    def fill(x):
        if isinstance(x, dict):
            return {k: fill(v) for k, v in x.items()}
        if isinstance(x, list):
            return [fill(v) for v in x]
        return re.sub("@([A-Z_]+)@", lambda m: values[m[1]], x) if isinstance(x, str) else x
    try:
        doc = fill(doc)
    except KeyError as ex:
        raise PublishError(f"hosting/wrangler.template.jsonc asks for {ex}, which is unknown", 2) from None
    if not isinstance(doc, dict) or doc.get("name") != WORKER:
        raise PublishError(f"the config names another Worker than {WORKER}: refused", 2)
    if (doc.get("assets") or {}).get("run_worker_first") is not True or doc.get("workers_dev") is not False:
        raise PublishError("the config would serve files without the Worker, or under a second address: refused", 2)
    if library and not (hosting / "worker" / "node_modules" / "@simplewebauthn" / "server").is_dir():
        raise PublishError(f"the Worker's library is not installed: run `{INSTALL.format('worker')}`", 2)
    s.out.mkdir(parents=True, exist_ok=True)
    write_private(s.out / CONFIG, json.dumps(doc, indent=1) + "\n")


# ---- publish ---------------------------------------------------------------------------------------------------------

def stored(s, assets):
    """{name: SHA-256} of the stored files."""
    root = assets / s.prefix
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}


def last_published(s):
    """The files of the last publish of this folder name, {} when there was none."""
    try:
        doc = json.loads((s.out / PUBLISHED).read_text(encoding="utf-8"))
        return doc["files"] if doc["prefix"] == s.prefix else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def publish(work, dry_run=False, forget=False, hosting=None, runner=run, say=print):
    """Upload the finished export. `forget`: the same files again, with the last key alone in the Worker's secret."""
    s = Settings(work, hosting)
    try:
        assets = export.deployable(work, s.out)
    except ValueError as ex:
        raise PublishError(str(ex)) from None
    files, before = stored(s, assets), last_published(s)
    if forget:
        old = sum((assets / s.prefix / name).read_bytes()[4] != s.keys[-1].id for name in files)
        if old:
            raise PublishError(f"{old} stored files still carry an older key: run `tools.web publish` first; no key was removed")
        if files != before:
            raise PublishError("the copy in WORK/hosting is not the published one: run `tools.web publish` first; no key was removed")
    write_config(s)
    new = [name for name, sha in files.items() if before.get(name) != sha]
    size = sum((assets / s.prefix / name).stat().st_size for name in new)
    say(f"publish: {len(files)} files, {len(new)} new or changed since the last publish, {size / 2**20:.1f} MiB")
    if dry_run:
        say("dry run: nothing uploaded")
        return
    if forget:
        write_keys(work, s.keys[-1:])
    keys = {str(k.id): k.file.hex() for k in (s.keys[-1:] if forget else s.keys)}
    secret = json.dumps({"ASSET_KEYS": json.dumps(keys)}).encode("ascii")  # the value of a secret is a string
    wrangler(s, ["deploy", "--secrets-file", "/dev/stdin"], secret, runner=runner)
    write_private(s.out / PUBLISHED, json.dumps({"prefix": s.prefix, "files": files}))
    say(f"deployed: {len(files)} files, {len(keys)} key{'' if len(keys) == 1 else 's'}")


def takedown(work, database=False, hosting=None, runner=run, say=print):
    """Delete our Worker at Cloudflare, and with it every version, the uploaded files and the secret; `database`: the passkeys
    and sessions too. The Worker goes first: without it nothing is served, whatever happens to the rest."""
    s = Emergency(work, hosting)
    stored_token()  # here, because the two steps below go on after an error and would ask twice
    s.config()
    failed = None
    try:
        wrangler(s, ["delete", "--force"], runner=runner)  # --force: no question (wrangler/src/delete.ts)
        (s.out / PUBLISHED).unlink(missing_ok=True)
        say("taken down: the Worker is deleted, nothing is served any more")
    except PublishError as ex:  # it may be gone since an earlier takedown: the database is deleted all the same
        failed = PublishError(f"{ex}. The Worker may still be there: look for {WORKER} in Cloudflare's dashboard and delete it by hand", ex.code)
    if database:
        try:
            s.config(d1_databases=[{"binding": "DB", "database_name": DATABASE, "database_id": setting(work, "database")}])
            wrangler(s, ["d1", "delete", DATABASE, "--skip-confirmation"], runner=runner)
            say("the database is deleted: every device registers again")
        except PublishError as ex:
            if not failed:
                raise
            say(f"the database is not deleted either: {ex}")
    if failed:
        raise failed


# ---- the gate --------------------------------------------------------------------------------------------------------

def execute(s, sql, runner=run):
    """The rows of the last statement. Every value in `sql` was made here from hex text or a whole number."""
    got = wrangler(s, ["d1", "execute", DATABASE, "--remote", "--json", "--yes", "--command", sql], level="log", runner=runner)
    try:
        doc = json.loads(got.out[got.out.index("["):])
        if not all(part["success"] is True for part in doc):
            raise ValueError("a statement failed")
        return doc[-1]["results"]
    except (ValueError, KeyError, TypeError, IndexError):
        raise PublishError(f"the database's answer was not understood (WORK/hosting/{LOG})") from None


def _day(seconds):
    return datetime.datetime.fromtimestamp(int(seconds), datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if seconds else "never"


def passkeys(s, runner):
    rows = execute(s, "SELECT id, created, used FROM passkeys ORDER BY created", runner)
    if not all(re.fullmatch("[0-9a-f]{64}", str(r.get("id"))) for r in rows):
        raise PublishError("the database's answer was not understood")
    return rows


def gate(work, action, ident=None, hosting=None, runner=run, say=print, now=time.time):
    """`invite`: a new code, which replaces the open one. `list`, `remove ID`: the passkeys. `revoke`: end every session and code."""
    if action == "remove" and not re.fullmatch("[0-9a-f]{4,64}", ident or ""):
        raise PublishError("a passkey is named by 4 or more characters of its id, as `gate list` prints it", 2)
    s = Settings(work, hosting)
    stored_token()  # here, because the life of a new code begins below and the passphrase takes time
    write_config(s, library=False)
    if action == "invite":
        code = "".join(secrets.choice(CODE_LETTERS) for _ in range(10))
        execute(s, "INSERT OR REPLACE INTO invites (id, hash, expires, tries) VALUES "
                   f"(1, '{hashlib.sha256(code.encode('ascii')).hexdigest()}', {int(now()) + CODE_SECS}, 0)", runner)
        say(f"code: {code[:5]}-{code[5:]}, for one device, 10 minutes; type it on that device at /auth/register of the site "
            '(sign-in page, "New device? Enter a code"); an older code is dead')
    elif action == "list":
        rows = passkeys(s, runner)
        say(f"passkeys: {len(rows)}")
        for r in rows:
            say(f"  {r['id'][:12]}  made {_day(r['created'])}, last used {_day(r['used'])}")
    elif action == "remove":
        found = [r["id"] for r in passkeys(s, runner) if r["id"].startswith(ident)]
        if len(found) != 1:
            raise PublishError("no passkey has this id" if not found else f"{len(found)} passkeys begin with this id: give more of it",
                               2 if found else 1)
        execute(s, f"DELETE FROM sessions WHERE passkey = '{found[0]}'; DELETE FROM passkeys WHERE id = '{found[0]}'", runner)
        say(f"removed: {found[0][:12]}; its sessions end within a minute")
    elif action == "revoke":
        execute(s, "DELETE FROM sessions; DELETE FROM invites; DELETE FROM challenges", runner)
        say("revoked: every session ends within a minute, and the open code is dead; the passkeys can sign in again")
    else:
        raise PublishError("unknown action", 2)


# ---- the probe -------------------------------------------------------------------------------------------------------

CLOSED = ("/", "/lines", "/account", "/today", "/modes", "/upgrades", "/stage/1", "/hero/1?q=1", "/search", "/search?q=a", "/search/titles.json",
          "/lore/unlisted", "/no-such-page", "/auth/device", "//account", "/%2e%2e/account", "/share/1/a.png")
OPEN = ("/glossary", "/lore")
UNCACHED = (None, "DYNAMIC", "BYPASS")
# The script that Cloudflare's bot protection adds to an HTML reply. It holds the request's own id, so no two replies are equal
# with it (MEASURED at the first launch); the site's Content-Security-Policy keeps it from running.
BOT_SCRIPT = re.compile(rb"<script>\(function\(\)\{function c\(\)\{(?:(?!</?script)[^<])*?window\.__CF\$cv\$params="
                        rb"\{r:'[0-9a-f]+',t:'[A-Za-z0-9+/=]+'\};(?:(?!</?script)[^<])*\}\)\(\);</script>")


def fetch(host, method, path):
    """(status, headers in lower case, body); no redirect is followed and no cookie is sent."""
    c = http.client.HTTPSConnection(host, timeout=30)
    try:
        c.request(method, path, headers={"User-Agent": "probe", "Accept-Encoding": "identity"})
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    finally:
        c.close()


def probe(work, say=print, note=print, get=fetch):
    """Ask the real site without a session. True when every private address is refused with one same page and nothing is cached.
    Neither the domain nor the folder's name is printed or asked for. When something private may show, the last line is the
    command that takes the site down; an error page and no answer show nothing."""
    host = setting(work, "host")
    files = [f"/{folder}p/000.bin" for folder in ("", "0" * 32 + "/", secrets.token_hex(16) + "/")]
    jobs = [("GET", a) for a in (*CLOSED, *files)] + [("HEAD", "/account"), ("POST", "/account")]
    refused = cached = answered = opened = signs = exposed = 0
    page = None

    def ask(method, path):
        nonlocal cached
        try:
            status, headers, body = get(host, method, path)
        except (OSError, http.client.HTTPException) as ex:
            note(f"  {method} {path}: no answer ({type(ex).__name__})")
            return None, b""
        if "%2e" in path and (status, headers.get("server"), headers.get("cf-ray")) == (400, "cloudflare", "-"):
            return "edge", b""  # Cloudflare refuses the address itself, before any Worker or cache: the reply has no request id
        body = BOT_SCRIPT.sub(b"", body, count=1)
        if headers.get("cf-cache-status") not in UNCACHED or not re.search("no-store|private", headers.get("cache-control", "")):
            cached += 1
            note(f"  {method} {path}: could be cached")
        if headers.get("cf-mitigated"):
            note(f"  {method} {path}: a page of Cloudflare's own, not the Worker")
            return None, b""
        return status, body
    for method, path in jobs:
        shown = "/FOLDER/p/000.bin" if path in files[1:] else path
        before = cached
        status, body = ask(method, path)
        if status == "edge":
            refused += 1
            continue
        shows = status is not None and status != 429 and status < 500
        if method == "GET":
            page = body if page is None and status == 401 else page
            good = status == 401 and body == page
        else:
            good = status == 401
        refused += good
        exposed += shows and (not good or cached > before)
        if not good:
            note(f"  {method} {shown}: {status}, not the refusal")
            answered += path in files and status == 200
    for path in OPEN:
        status, body = ask("GET", path)
        opened += status == 200 and b"/static/copy.js" in body
    status, body = ask("GET", "/auth/register")
    signs = int(status == 200 and body != page)
    say(f"probe: {refused} of {len(jobs)} requests refused through the domain; {cached} cache-eligible; {answered} asset paths answer; "
        f"sign-in page {signs} of 1; open pages {opened} of {len(OPEN)}")
    if exposed:
        note(f"{exposed} private addresses were not refused as they must be. Take the site down now: `{TAKEDOWN}`")
    return refused == len(jobs) and not cached and not answered and signs == 1 and opened == len(OPEN)
