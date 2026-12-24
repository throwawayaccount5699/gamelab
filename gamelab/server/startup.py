"""The client's startup file over plain HTTP: path rule, request head parsing, the response.

A cold client (no login yet) first downloads `mystical.codee`, the file that holds the client's startup code, from
its CDN list. With DNS rejected the HTTPS entries fail and it falls to a plain-HTTP entry, which the emulator
redirect lands on the offline server's port (docs/server/README.md). This module answers that one request with a
file the maintainer put in WORK; the server never fetches it and never edits it (the client checks its own hashes).

Evidence:
- The path rule is the client's: `lock_mystical_code` false gives `mystical/<region>/mystical.codee?v=<n>`, true gives
  `mystical/compatibility/mystical.<pkgBuildNo>.codee`. READ IN CODE (WORK/decompiled/hu_App.lua 4538-4564; config
  names at 288 and 264, 284).
- The request is `GET <path>?v=<n>?t=<ms> HTTP/1.1` with three headers, one request per connection, so the part after
  the first `?` is ignored. MEASURED (7 of 7 captured heads; counts only).
- A gate frame starts with a u32be length of at most 16 MiB, so its first byte is 0x00 or 0x01; an HTTP method
  starts with A-Z. READ IN CODE (gamelab/framing.py, max_body).
"""
import json
from pathlib import Path

from gamelab.paths import ensure_outside_repo, work_dir

MAX_HEAD = 8192
MAX_FILE = 16 * 1024 * 1024


def code_path(config):
    """The request path of the startup file for a decoded Game.json. ValueError when `region` (or `pkgBuildNo` under
    `lock_mystical_code`) is missing or empty."""
    if config.get("lock_mystical_code"):
        build = config.get("pkgBuildNo")
        if build is None or str(build) == "":
            raise ValueError("lock_mystical_code is set but pkgBuildNo is missing or empty")
        return f"/mystical/compatibility/mystical.{build}.codee"
    region = config.get("region")
    if region is None or str(region) == "":
        raise ValueError("region is missing or empty")
    return f"/mystical/{region}/mystical.codee"


def is_http(first_bytes):
    return bool(first_bytes) and 0x41 <= first_bytes[0] <= 0x5A


def parse_head(buf):
    """(method, target) once the blank line has arrived, None while the head is incomplete. ValueError past
    MAX_HEAD bytes or on a malformed request line."""
    end = buf.find(b"\r\n\r\n")
    if end < 0:
        if len(buf) > MAX_HEAD:
            raise ValueError("request head too long")
        return None
    if end > MAX_HEAD:
        raise ValueError("request head too long")
    line = buf[:end].split(b"\r\n", 1)[0]
    parts = line.split(b" ")
    if len(parts) != 3 or not parts[2].startswith(b"HTTP/") or not parts[0] or not parts[1]:
        raise ValueError("malformed request line")
    try:
        return parts[0].decode("ascii"), parts[1].decode("ascii")
    except UnicodeDecodeError:
        raise ValueError("malformed request line") from None


def _response(status, body=b"", content_type=None):
    head = f"HTTP/1.1 {status}\r\n"
    if content_type:
        head += f"Content-Type: {content_type}\r\n"
    head += f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
    return head.encode("ascii") + body


def respond(method, target, path, body):
    """(status code, response bytes). A `Range` header is ignored: the whole file always goes out."""
    if method != "GET":
        return 405, _response("405 Method Not Allowed")
    if target.split("?", 1)[0] != path:
        return 404, _response("404 Not Found")
    return 200, _response("200 OK", body, "application/octet-stream")


def load_file(path, max_size=MAX_FILE):
    """The file's bytes. Outside the repository only; it must exist and hold 1 to `max_size` bytes."""
    p = ensure_outside_repo(path)
    if not p.is_file():
        raise ValueError(f"startup file not found: {p}")
    size = p.stat().st_size
    if size < 1:
        raise ValueError(f"startup file is empty: {p}")
    if size > max_size:
        raise ValueError(f"startup file is {size} bytes, over the {max_size} limit: {p}")
    return Path(p).read_bytes()


def load_startup(path):
    """(request path, file bytes) for `--startup-file`: the file through `load_file` and the request path from the
    work folder's decoded Game.json through `code_path`. Shared by the server and `tools.srv_run --cold`, so both
    refuse the same inputs. OSError or ValueError (InsideRepoError is one) with the reason; never the content."""
    config_file = work_dir("igame") / "jsone" / "Game.json"
    try:
        config = json.loads(config_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"Game.json not found: {config_file}") from None
    except ValueError as e:
        raise ValueError(f"Game.json is not usable: {type(e).__name__}") from None
    if not isinstance(config, dict):
        raise ValueError("Game.json is not usable: not a JSON object")
    return code_path(config), load_file(path)
