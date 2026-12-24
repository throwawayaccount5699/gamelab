"""Check the client's startup file (`mystical.codee`) before the client sees it (SRV-3).

    python -m tools.mystical check [FILE]     # default: WORK/mystical/mystical.codee
    python -m tools.mystical fetch --dry-run  # print the one request `fetch` would send, host masked
    python -m tools.mystical fetch --yes-live # send it (one live request), install the file if `check` is 3 of 3

Why: the offline server serves this file unchanged (gamelab/server/startup.py), so a wrong file shows up only as a
client error code. `check` asks three things on the host first: does the container decode with the asset key, does
its header digest equal XXH64 of the payload, and does the payload compile as a Lua chunk.

What a pass proves: a valid container (no bytes after its own padding) that holds Lua. It does not prove the file is
the startup file: any game script in the same container passes. `check` prints a line saying so.

Evidence:
- The client compares a header hash with a data hash, decodes with the same native `encrypt.decode` as the `.jsone`
  configs, then runs `load()`. READ IN CODE (WORK/decompiled/hu_App.lua 4776-4843, 4990-5038).
- The container digest equals XXH64 of the payload in 14 of 14 `.jsone` files and 22506 of 22506 pack entries, over
  the device files and two IPA copies. MEASURED (1 run, read-only count).
  That `.codee` uses the same container and digest rule is ASSUMED until `check` passes on the real file.
- The chunk is only compiled, never called, in a child process with a timeout, so a crash or a hang reads as "no".
  It is client code: it is never executed here.
- The package and patch lines are a byte search for the names `packageInfo` and `latest_patches_pkgname`. The client
  reads `latest_patches_pkgname` from the package-info table, which `GetCurrentPackageInfo` takes from
  `ed.packageInfo` (READ IN CODE, WORK/decompiled/hu_App.lua 5398-5405 and 5548-5555). A name being present does not
  prove a value is set: ASSUMED hint, not one of the three checks.

The key comes from WORK/keys/ at run time. The command prints counts and yes/no only: never content, the digest or an
inner path. Exit 0 if and only if all three checks pass, 1 if some fail, 2 when the file or key is missing or
unusable (a key of 4 to 56 bytes) or the file lies inside the repository.
"""
import argparse
import gzip
import http.client
import json
import os
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path
from urllib.parse import urlsplit

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import pkg  # noqa: E402
from gamelab.langdb import xxh64  # noqa: E402
from gamelab.server.startup import MAX_FILE, code_path  # noqa: E402
from gamelab.paths import InsideRepoError, ensure_outside_repo, work_dir  # noqa: E402

LOAD_TIMEOUT = 10
KEY_LENGTHS = range(4, 57)  # Blowfish key sizes the cipher accepts, in bytes
# Reads the chunk from stdin and compiles it with the loader's own mode; exit 0 only if `load` returned a function.
CHILD = (
    "import sys\n"
    "from lupa import lua54\n"
    "data = sys.stdin.buffer.read()\n"
    "lua = lua54.LuaRuntime(encoding=None)\n"
    "ok = lua.eval('function(d, m) return load(d, \"=chunk\", m) ~= nil end')\n"
    "sys.exit(0 if ok(data, b'b' if data[:1] == b'\\x1b' else b't') else 1)\n"
)


def default_file():
    return work_dir("mystical") / "mystical.codee"


def key_file():
    return work_dir("keys") / "asset.key"


def compiles(payload, timeout=LOAD_TIMEOUT):
    """True if `payload` compiles as a Lua chunk (text or bytecode). Never calls it; any failure is False."""
    if not payload:
        return False
    try:
        done = subprocess.run([sys.executable, "-c", CHILD], input=payload, capture_output=True, timeout=timeout)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return done.returncode == 0


def trailing_bytes(blob):
    """True if `blob` (an entry that decoded) holds bytes after its plaintext size rounded up to the cipher's 8-byte
    blocks: `gamelab.pkg.decrypt` cuts the plaintext to the size field and would hide them."""
    size, = struct.unpack_from("<I", blob, 4)
    return len(blob) != 8 + size + -size % 8


def check(blob, key):
    """-> (lines, passed): the report lines for one file's bytes (no content, no digest, no path)."""
    lines = [f"size: {len(blob)} bytes"]
    passed = 0
    payload = None
    try:
        _, digest, payload = pkg.decode(blob, key)
        if trailing_bytes(blob):
            payload = None
            lines.append("container: bytes after the container's own padding")
        else:
            lines.append("container: ok")
            passed += 1
    except (pkg.PkgError, struct.error, OverflowError, ValueError) as e:
        # the exception text can quote file or decrypted bytes: print its class only
        lines.append(f"container: invalid ({type(e).__name__})")
    hash_ok = False
    if payload is not None:
        # exact: the client compares the header hash with a plain `~=` (hu_App.lua 4776-4843); whether its native
        # helper normalises case or padding is unknown, so an upper-case or padded digest reads as "no"
        hash_ok = digest == f"{xxh64(payload):016x}"
    lines.append(f"hash: header equals payload XXH64: {'yes' if hash_ok else 'no'}")
    passed += hash_ok
    chunk_ok = payload is not None and compiles(payload)
    kind = "bytecode" if payload and payload[:1] == b"\x1b" else "text"
    lines.append(f"chunk: loads as Lua ({kind}): {'yes' if chunk_ok else 'no'}")
    passed += chunk_ok
    lines.append("note: a pass shows a valid container holding Lua, not that this is the startup file")
    named = payload or b""
    lines.append(f"package named: {'yes' if b'packageInfo' in named else 'no'}; "
                 f"patch named: {'yes' if b'latest_patches_pkgname' in named else 'no'} (ASSUMED hint)")
    lines.append(f"mystical file: {passed} of 3 checks pass")
    return lines, passed


def run_check(path=None, key=None):
    """Print the report; return the exit code."""
    try:
        path = ensure_outside_repo(path) if path else default_file()
    except InsideRepoError as e:
        print(f"refused: {e}")
        return 2
    if not path.is_file():
        print(f"no file: put the startup file at {default_file()} (or name it); it is never committed.")
        return 2
    if key is None:
        if not key_file().is_file():
            print(f"no key: put the asset key in {key_file()} (docs/design.md, \"Imported work\"). It is never committed.")
            return 2
        key = key_file().read_bytes().strip()
    if len(key) not in KEY_LENGTHS:
        print(f"bad key: the asset key must be 4 to 56 bytes, this one is {len(key)} (docs/design.md, "
              "\"Imported work\").")
        return 2
    lines, passed = check(path.read_bytes(), key)
    print("\n".join(lines))
    return 0 if passed == 3 else 1


# --- fetch (SRV-3) ----------------------------------------------------------------------------------------------------
# What the client does, READ IN CODE: `App:GetMysticalCodeSuffix` (WORK/decompiled/hu_App.lua 4538-4566) gives
# `mystical/<region>/mystical.codee?v=<floor(os.time()/900)>` (or, when `lock_mystical_code` is set,
# `mystical/compatibility/mystical.<pkgBuildNo>.codee`); `App:LoadMysticalCode` (hu_App.lua 4568-4750) hands it to
# `App:SendHttpRequest` (hu_App.lua 9180-9260), which builds `ed.HttpHelper` over the `cdn_list` of Game.json;
# `HttpHelper` requests `currCdn .. url` through `ed.HttpRequest.Get` (WORK/decompiled/game_base.lua 152630-152660).
# The client falls to the plain-HTTP `cdn_list` entry once both HTTPS primaries are down (hu_CdnHealthManager.lua
# 1551-1575, `AllowEmergencyCdn`). Where `?t=<ms>` is appended: in no Lua file, and not as a literal in the IL2CPP
# string literals, so it is added below the Lua (native HttpRequest). Its form is MEASURED instead: 7 of 7 captured
# heads are `GET <path>?v=<n>?t=<ms> HTTP/1.1`, Host, `Accept: */*`, `Accept-Encoding: deflate, gzip`, in that order,
# and `<n>` equals floor(t/1000/900) in 7 of 7. Under `lock_mystical_code` no head was captured, so
# `fetch` refuses that config and sends nothing.
# One GET, no retry, no redirect followed, only on `--yes-live`. The host comes from Game.json at run time and is
# never printed, logged or stored in the repository.
HEADERS = (("Accept", "*/*"), ("Accept-Encoding", "deflate, gzip"))
FETCH_TIMEOUT = 20


class FetchError(Exception):
    """A reason to stop; the text never holds the host, the body or a header value."""


def default_config():
    return work_dir("igame") / "jsone" / "Game.json"


def build_request(config, now=None):
    """-> (host, port, target, headers): the request the client sends to the config's single plain-HTTP CDN entry.
    `headers` is the ordered (name, value) list including Host. FetchError on a missing or ambiguous entry."""
    now = time.time() if now is None else now
    entries = [e for e in config.get("cdn_list") or [] if isinstance(e, str) and e.lower().startswith("http://")]
    if len(entries) != 1:
        raise FetchError(f"cdn_list needs exactly one http:// entry, found {len(entries)}")
    parts = urlsplit(entries[0])
    if not parts.hostname:
        raise FetchError("the http entry of cdn_list has no host")
    if config.get("lock_mystical_code"):
        # no captured head has this request shape (the `?t=` form is unconfirmed), so nothing is sent for it
        raise FetchError("lock_mystical_code is set: that request shape is unconfirmed, nothing sent")
    try:
        path = code_path(config)
    except ValueError as e:
        raise FetchError(str(e)) from None
    # the client's `currCdn .. url`: the entry's own path prefix (normally "/") then the suffix without its slash
    prefix = parts.path if parts.path.endswith("/") else parts.path + "/"
    target = prefix + path.lstrip("/")
    target += f"?v={int(now // 900)}?t={int(now * 1000)}"
    port = parts.port or 80
    host = parts.hostname if port == 80 else f"{parts.hostname}:{port}"
    return parts.hostname, port, target, (("Host", host),) + HEADERS


def describe(request):
    """The request as text with the host masked, for `--dry-run` and the run log."""
    _, port, target, headers = request
    lines = [f"GET {target} HTTP/1.1"]
    lines += [f"{n}: {'<masked>' if n == 'Host' else v}" for n, v in headers]
    return "\n".join(lines) + f"\n(port {port}, one request, no retry)"


def _inflate(body, wbits):
    d = zlib.decompressobj(wbits)
    out = d.decompress(body, MAX_FILE + 1)  # stops at the limit: a small body cannot inflate to gigabytes
    if len(out) <= MAX_FILE and not d.eof:
        raise zlib.error("truncated stream")
    return out


def decode_body(body, encoding):
    """Undo the transfer's Content-Encoding (the client asked for deflate and gzip), inflating at most MAX_FILE + 1
    bytes. FetchError on a bad stream or a body over the limit."""
    enc = (encoding or "").strip().lower()
    try:
        if enc in ("", "identity"):
            out = body
        elif enc in ("gzip", "x-gzip"):
            out = _inflate(body, 16 + zlib.MAX_WBITS)
        elif enc == "deflate":
            try:
                out = _inflate(body, zlib.MAX_WBITS)
            except zlib.error:
                out = _inflate(body, -zlib.MAX_WBITS)  # raw deflate, which some servers send under this name
        else:
            raise FetchError("unknown Content-Encoding")
    except zlib.error:
        raise FetchError("the body could not be decoded") from None
    if len(out) > MAX_FILE:
        raise FetchError(f"the body is over the {MAX_FILE} byte limit")
    return out


def send(request, timeout=FETCH_TIMEOUT):
    """One GET with exactly the request's head; -> the decoded body. FetchError on any failure."""
    host, port, target, headers = request
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.putrequest("GET", target, skip_host=True, skip_accept_encoding=True)
        for name, value in headers:
            conn.putheader(name, value)
        conn.endheaders()
        resp = conn.getresponse()
        if resp.status != 200:
            raise FetchError(f"the server answered status {resp.status}")
        body = resp.read(MAX_FILE + 1)  # http.client undoes chunked framing
        encoding = resp.getheader("Content-Encoding")
    except FetchError:
        raise
    except (OSError, http.client.HTTPException) as e:
        raise FetchError(f"the request failed ({type(e).__name__})") from None
    finally:
        conn.close()
    body = decode_body(body, encoding)
    if not body:
        raise FetchError("the body is empty")
    return body


def check_out(out):
    """FetchError unless `out` can be written: not a directory, and its nearest existing parent is a writable folder."""
    if out.is_dir():
        raise FetchError(f"{out} is a directory")
    parent = out.parent
    while not parent.exists() and parent != parent.parent:
        parent = parent.parent
    if not parent.is_dir() or not os.access(parent, os.W_OK | os.X_OK):
        raise FetchError(f"cannot write under {parent}")


def run_fetch(config_file=None, out=None, key=None, force=False, dry_run=False, yes_live=False, now=None, send_fn=send):
    """Print what happens; return the exit code: 0 installed or dry run, 1 the server or the file failed, 2 refused."""
    try:
        out = ensure_outside_repo(out) if out else default_file()
        if not dry_run and not yes_live:
            print("refused: this sends one live request; pass --yes-live (or --dry-run to only print it).")
            return 2
        config_file = Path(config_file) if config_file else default_config()
        try:
            config = json.loads(config_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise FetchError(f"Game.json is missing or unusable: {config_file}") from None
        if not isinstance(config, dict):
            raise FetchError("Game.json is not a JSON object")
        request = build_request(config, now)
        check_out(out)
    except (InsideRepoError, FetchError) as e:
        print(f"refused: {e}")
        return 2
    print(describe(request))
    if dry_run:
        print("dry run: nothing sent")
        return 0
    if out.exists() and not force:
        print(f"refused: {out} exists; pass --force to replace it (nothing was sent).")
        return 2
    if key is None:
        if not key_file().is_file():
            print(f"no key: put the asset key in {key_file()} (nothing was sent).")
            return 2
        key = key_file().read_bytes().strip()
    if len(key) not in KEY_LENGTHS:
        print("bad key: the asset key must be 4 to 56 bytes (nothing was sent).")
        return 2
    try:
        body = send_fn(request)
    except FetchError as e:
        print(f"fetch failed: {e}")
        return 1
    lines, passed = check(body, key)
    print("\n".join(lines))
    out.parent.mkdir(parents=True, exist_ok=True)
    if passed != 3:
        rejected = out.with_name(out.name + ".rejected")
        rejected.write_bytes(body)
        print(f"rejected: kept as {rejected}; not installed.")
        return 1
    tmp = out.with_name(out.name + ".part")
    tmp.write_bytes(body)
    tmp.replace(out)
    print(f"installed: {out}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="check a startup file")
    c.add_argument("file", nargs="?", help="default: WORK/mystical/mystical.codee")
    f = sub.add_parser("fetch", help="one GET of the startup file from the config's plain-HTTP CDN entry (SRV-3)")
    f.add_argument("--yes-live", action="store_true", help="really send the one request")
    f.add_argument("--dry-run", action="store_true", help="print the request (host masked) and send nothing")
    f.add_argument("--force", action="store_true", help="replace an existing file")
    f.add_argument("--config", help="default: WORK/igame/jsone/Game.json")
    f.add_argument("--out", help="default: WORK/mystical/mystical.codee")
    args = ap.parse_args(argv)
    if args.cmd == "fetch":
        return run_fetch(args.config, args.out, force=args.force, dry_run=args.dry_run, yes_live=args.yes_live)
    return run_check(args.file)


if __name__ == "__main__":
    sys.exit(main())
