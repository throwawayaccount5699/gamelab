import gzip
import json
import os
import re
import tempfile
import unittest
import zlib
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

import lz4.block

from gamelab.langdb import xxh64
from gamelab.paths import work_dir
from tests.test_pkg import KEY, container, encrypt
from tools import clean_streams, mystical

TEXT = b"local x = 1\nreturn x\n"


def blob(payload, digest=None, key=KEY):
    digest = f"{xxh64(payload):016x}".encode() if digest is None else digest
    return encrypt(container(payload, digest=digest), key)


def report(data, key=KEY):
    return mystical.check(data, key)


class Check(unittest.TestCase):
    def test_right_digest_and_text_chunk(self):
        lines, passed = report(blob(TEXT))
        self.assertEqual(passed, 3)
        self.assertIn("container: ok", lines)
        self.assertIn("hash: header equals payload XXH64: yes", lines)
        self.assertIn("chunk: loads as Lua (text): yes", lines)
        self.assertEqual(lines[-1], "mystical file: 3 of 3 checks pass")

    def test_bytecode_chunk(self):
        from lupa import lua54
        lua = lua54.LuaRuntime(encoding=None)
        code = bytes(lua.eval("string.dump")(lua.eval("load")(b"return 1")))
        lines, passed = report(blob(code))
        self.assertEqual(passed, 3)
        self.assertIn("chunk: loads as Lua (bytecode): yes", lines)

    def test_wrong_digest(self):
        lines, passed = report(blob(TEXT, digest=b"0123456789abcdef"))
        self.assertEqual(passed, 2)
        self.assertIn("hash: header equals payload XXH64: no", lines)

    def test_not_lua(self):
        lines, passed = report(blob(b"this is ( not lua"))
        self.assertEqual(passed, 2)
        self.assertIn("chunk: loads as Lua (text): no", lines)

    def test_broken_inputs_are_a_container_error_without_traceback(self):
        good = blob(TEXT)
        for bad in (os.urandom(200), b"", good[:20], good[:-3]):
            lines, passed = report(bad)
            self.assertEqual(passed, 0)
            self.assertTrue(lines[1].startswith("container: ") and lines[1] != "container: ok", lines)
            self.assertIn("chunk: loads as Lua (text): no", lines)

    def test_wrong_key(self):
        lines, passed = report(blob(TEXT), key=b"another-synthetic-key")
        self.assertEqual(passed, 0)
        self.assertNotEqual(lines[1], "container: ok")

    def test_upper_case_or_padded_digest_is_no(self):
        good = f"{xxh64(TEXT):016x}"
        for digest in (good.upper(), " " + good[1:], good + " ", good + "\n"):
            lines, passed = report(blob(TEXT, digest=digest.encode()))
            self.assertEqual(passed, 2, digest)
            self.assertIn("hash: header equals payload XXH64: no", lines)

    def test_note_says_this_is_not_proof_of_the_startup_file(self):
        lines, passed = report(blob(TEXT))
        self.assertEqual(passed, 3)
        self.assertIn("note: a pass shows a valid container holding Lua, not that this is the startup file", lines)
        self.assertEqual(lines[-1], "mystical file: 3 of 3 checks pass")

    def test_bytes_after_the_containers_padding_fail_the_container(self):
        good = blob(TEXT)
        self.assertEqual(report(good)[1], 3)
        for extra in (1, 3, 7, 8, 16, 24):  # multiples of 8 slip past the cipher's own length check
            lines, passed = report(good + b"\x41" * extra)
            self.assertEqual(passed, 0, extra)
            self.assertNotEqual(lines[1], "container: ok", extra)

    def test_crash_inputs_become_container_errors_without_content(self):
        import struct
        good = blob(TEXT)
        plain_junk = encrypt(b"#$" + b"\xff" * 30)
        packed = lz4.block.compress(TEXT, store_size=False)
        huge_size = encrypt(container(TEXT)[:-len(packed) - 4] + struct.pack("<I", 0x80000000) + packed)
        for bad in (b"\xff\xff\xff\xff", b"\xff" * 5, b"\xff" * 6, b"\xff" * 7, huge_size, plain_junk):
            lines, passed = report(bad)
            self.assertEqual(passed, 0, bad[:8])
            self.assertTrue(lines[1].startswith("container: invalid ("), lines)
        lines, _ = report(good, key=b"abc")  # a key the cipher refuses
        self.assertEqual(lines[1][:20], "container: invalid (")

    def test_container_line_quotes_no_bytes(self):
        for bad in (b"\xff\xff\xff\xffSECRETFILEBYTES", encrypt(b"SECRETPLAINBYTES1")):
            lines, _ = report(bad)
            self.assertNotIn("SECRET", "\n".join(lines))
            self.assertRegex(lines[1], r"^container: invalid \(\w+\)$")

    def test_hang_reads_as_no(self):
        # a payload that would loop forever if it were run is only compiled: still quick, and a child that hangs is "no"
        self.assertTrue(mystical.compiles(b"while true do end"))
        with mock.patch.object(mystical, "CHILD", "import time\ntime.sleep(30)\n"):
            self.assertFalse(mystical.compiles(TEXT, timeout=0.5))
        with mock.patch.object(mystical, "CHILD", "import os\nos.abort()\n"):
            self.assertFalse(mystical.compiles(TEXT))

    def test_output_has_no_content_digest_or_path(self):
        payload = TEXT + b"-- SECRETCONTENT\n"
        lines, _ = report(blob(payload))
        text = "\n".join(lines)
        for leak in ("SECRETCONTENT", f"{xxh64(payload):016x}", "luac_tmp", "a_1.lua"):
            self.assertNotIn(leak, text)

    def test_named_hint(self):
        lines, _ = report(blob(TEXT + b"-- packageInfo\n"))
        self.assertIn("package named: yes; patch named: no (ASSUMED hint)", lines)
        lines, _ = report(blob(TEXT + b"-- packageInfo latest_patches_pkgname\n"))
        self.assertIn("package named: yes; patch named: yes (ASSUMED hint)", lines)
        lines, _ = report(blob(TEXT + b"-- patchInfo\n"))
        self.assertIn("patch named: no", lines[-2])


class Command(unittest.TestCase):
    def run_check(self, path, key=KEY):
        out = StringIO()
        with redirect_stdout(out):
            code = mystical.run_check(path, key)
        return code, out.getvalue()

    def test_exit_codes_and_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            if str(Path(d).resolve()).startswith(str(Path(__file__).resolve().parents[1])):
                self.skipTest("temp folder is inside the repository")
            good, bad = Path(d, "good"), Path(d, "bad")
            good.write_bytes(blob(TEXT))
            bad.write_bytes(blob(TEXT, digest=b"0" * 16))
            self.assertEqual(self.run_check(str(good))[0], 0)
            code, out = self.run_check(str(bad))
            self.assertEqual(code, 1)
            self.assertIn("mystical file: 2 of 3 checks pass", out)
            code, out = self.run_check(str(Path(d, "nothing")))
            self.assertEqual(code, 2)
            self.assertIn("no file: put the startup file at", out)
            self.assertNotIn("Traceback", out)

    def test_file_inside_repository_is_refused(self):
        inside = Path(__file__).resolve()
        code, out = self.run_check(str(inside))
        self.assertEqual(code, 2)
        self.assertIn("refused", out)

    def test_unusable_key_exits_2_with_a_message(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d, "f")
            f.write_bytes(blob(TEXT))
            for key in (b"", b"abc", b"k" * 57):
                code, out = self.run_check(str(f), key=key)
                self.assertEqual(code, 2, key)
                self.assertIn("bad key", out)
                self.assertNotIn("Traceback", out)

    def test_no_key_names_where_to_put_it(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(mystical, "key_file", lambda: Path(d, "asset.key")):
            f = Path(d, "f")
            f.write_bytes(b"x")
            code, out = self.run_check(str(f), key=None)
        self.assertEqual(code, 2)
        self.assertIn("no key", out)

    def test_real_file(self):
        path = work_dir("mystical") / "mystical.codee"
        if not path.is_file() or not mystical.key_file().is_file():
            self.skipTest("no startup file or asset key in the work folder")
        lines, passed = mystical.check(path.read_bytes(), mystical.key_file().read_bytes().strip())
        self.assertEqual(passed, 3, lines)


class Loopback:
    """A one-connection-at-a-time loopback HTTP server that records each request head and sends canned bytes."""

    def __init__(self, reply):
        import socket
        import threading
        self.reply, self.heads = reply, []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self.sock.settimeout(0.1)  # closing a socket does not wake a blocked accept() on macOS
        self.stopped = False
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        import socket
        while not self.stopped:
            try:
                c, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with c:
                buf = b""
                while b"\r\n\r\n" not in buf:
                    got = c.recv(4096)
                    if not got:
                        break
                    buf += got
                self.heads.append(buf)
                c.sendall(self.reply)

    def close(self):
        self.stopped = True
        self.sock.close()
        self.thread.join(5)


def http_reply(body, status="200 OK", extra=""):
    return (f"HTTP/1.1 {status}\r\n{extra}Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode() + body


def chunked_reply(body):
    mid = len(body) // 2
    out = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
    for part in (body[:mid], body[mid:]):
        out += f"{len(part):x}\r\n".encode() + part + b"\r\n"
    return out + b"0\r\n\r\n"


def captured_ms(head):
    """The `?t=` of a captured startup-file request; None when tools.clean_streams has filled its query."""
    line = head.split(b"\r\n")[0]
    if re.search(rb"\?" + clean_streams.FILL + rb"+ HTTP/", line):
        return None
    found = re.search(rb"\?t=(\d+) ", line)
    assert found, "a captured head without ?t="
    return int(found[1])


class Fetch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "m" / "mystical.codee"
        self.servers = []

    def run_fetch(self, reply, config=None, force=False, yes_live=True, dry_run=False, key=KEY):
        srv = Loopback(reply)
        self.servers.append(srv)
        self.addCleanup(srv.close)
        cfg = {"region": "xx", "cdn_list": ["https://a.invalid/", f"http://127.0.0.1:{srv.port}/"]}
        cfg.update(config or {})
        cf = Path(self.tmp.name) / "Game.json"
        cf.write_text(json.dumps(cfg), encoding="utf-8")
        out = StringIO()
        with redirect_stdout(out):
            code = mystical.run_fetch(cf, self.out, key=key, force=force, dry_run=dry_run, yes_live=yes_live)
        return code, out.getvalue(), srv

    def test_plain_200_installs_with_the_clients_head(self):
        good = blob(TEXT)
        code, text, srv = self.run_fetch(http_reply(good))
        self.assertEqual(code, 0, text)
        self.assertEqual(self.out.read_bytes(), good)
        self.assertEqual(len(srv.heads), 1)
        lines = srv.heads[0].split(b"\r\n")
        self.assertRegex(lines[0].decode(), r"^GET /mystical/xx/mystical\.codee\?v=\d+\?t=\d{13} HTTP/1.1$")
        self.assertEqual(lines[1:], [f"Host: 127.0.0.1:{srv.port}".encode(), b"Accept: */*",
                                     b"Accept-Encoding: deflate, gzip", b"", b""])

    def test_gzip_deflate_and_chunked(self):
        good = blob(TEXT)
        for reply in (http_reply(gzip.compress(good), extra="Content-Encoding: gzip\r\n"),
                      http_reply(zlib.compress(good), extra="Content-Encoding: deflate\r\n"),
                      chunked_reply(good)):
            self.out.unlink(missing_ok=True)
            code, text, _ = self.run_fetch(reply)
            self.assertEqual(code, 0, text)
            self.assertEqual(self.out.read_bytes(), good)

    def test_404_installs_nothing(self):
        code, text, _ = self.run_fetch(http_reply(b"", status="404 Not Found"))
        self.assertEqual(code, 1)
        self.assertIn("status 404", text)
        self.assertFalse(self.out.exists())

    def test_refused_connection(self):
        import socket
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        cf = Path(self.tmp.name) / "Game.json"
        cf.write_text(json.dumps({"region": "xx", "cdn_list": [f"http://127.0.0.1:{port}/"]}), encoding="utf-8")
        out = StringIO()
        with redirect_stdout(out):
            code = mystical.run_fetch(cf, self.out, key=KEY, yes_live=True)
        self.assertEqual(code, 1)
        self.assertIn("fetch failed", out.getvalue())
        self.assertNotIn("Traceback", out.getvalue())
        self.assertFalse(self.out.exists())

    def test_empty_body(self):
        code, text, _ = self.run_fetch(http_reply(b""))
        self.assertEqual(code, 1)
        self.assertIn("empty", text)
        self.assertFalse(self.out.exists())

    def test_body_that_fails_check_is_kept_as_rejected(self):
        bad = blob(TEXT, digest=b"0123456789abcdef")
        code, text, _ = self.run_fetch(http_reply(bad))
        self.assertEqual(code, 1)
        self.assertIn("2 of 3", text)
        self.assertFalse(self.out.exists())
        self.assertEqual(self.out.with_name("mystical.codee.rejected").read_bytes(), bad)

    def test_existing_file_needs_force_and_nothing_is_sent(self):
        self.out.parent.mkdir(parents=True)
        self.out.write_bytes(b"old")
        code, text, srv = self.run_fetch(http_reply(blob(TEXT)))
        self.assertEqual(code, 2)
        self.assertEqual(srv.heads, [])
        self.assertEqual(self.out.read_bytes(), b"old")
        code, _, srv = self.run_fetch(http_reply(blob(TEXT)), force=True)
        self.assertEqual(code, 0)
        self.assertEqual(len(srv.heads), 1)

    def test_no_http_entry_or_two(self):
        for cdn in (["https://a.invalid/"], ["http://127.0.0.1:1/", "http://127.0.0.2:1/"]):
            code, text, srv = self.run_fetch(http_reply(blob(TEXT)), config={"cdn_list": cdn})
            self.assertEqual(code, 2)
            self.assertIn("exactly one http:// entry", text)
            self.assertEqual(srv.heads, [])

    def test_needs_yes_live_and_dry_run_sends_nothing(self):
        code, text, srv = self.run_fetch(http_reply(blob(TEXT)), yes_live=False)
        self.assertEqual((code, srv.heads), (2, []))
        self.assertIn("--yes-live", text)
        code, text, srv = self.run_fetch(http_reply(blob(TEXT)), yes_live=False, dry_run=True)
        self.assertEqual((code, srv.heads), (0, []))
        self.assertIn("Host: <masked>", text)
        self.assertNotIn("127.0.0.1", text)

    def test_locked_config_is_refused_and_nothing_sent(self):
        with self.assertRaises(mystical.FetchError):
            mystical.build_request({"lock_mystical_code": True, "pkgBuildNo": 7, "cdn_list": ["http://h/"]})
        code, text, srv = self.run_fetch(http_reply(blob(TEXT)), config={"lock_mystical_code": True, "pkgBuildNo": 7})
        self.assertEqual((code, srv.heads), (2, []))
        self.assertIn("unconfirmed", text)

    def test_missing_region(self):
        with self.assertRaises(mystical.FetchError):
            mystical.build_request({"cdn_list": ["http://h/"]})

    def test_inflated_size_is_limited_while_inflating(self):
        small = gzip.compress(b"\0" * (mystical.MAX_FILE + 10))  # about 16 KiB that inflates past the limit
        self.assertLess(len(small), 100000)
        with self.assertRaises(mystical.FetchError) as ctx:
            mystical.decode_body(small, "gzip")
        self.assertIn("over the", str(ctx.exception))
        with self.assertRaises(mystical.FetchError) as ctx:
            mystical.decode_body(b"not gzip", "gzip")
        self.assertIn("could not be decoded", str(ctx.exception))
        with self.assertRaises(mystical.FetchError) as ctx:
            mystical.decode_body(gzip.compress(b"abc" * 100)[:-9], "gzip")  # truncated
        self.assertIn("could not be decoded", str(ctx.exception))

    def test_unwritable_out_is_refused_before_the_request(self):
        Path(self.tmp.name, "afile").write_text("x", encoding="utf-8")
        for out in (Path(self.tmp.name), Path(self.tmp.name) / "afile" / "sub" / "x"):
            self.out = out
            code, text, srv = self.run_fetch(http_reply(blob(TEXT)))
            self.assertEqual((code, srv.heads), (2, []), text)

    def test_file_inside_repository_is_refused(self):
        out = StringIO()
        with redirect_stdout(out):
            code = mystical.run_fetch(None, Path(__file__), dry_run=True)
        self.assertEqual(code, 2)

    def test_captured_ms(self):
        """Only a filled query gives None; a head without `?t=` for another reason fails the test that reads it."""
        self.assertEqual(captured_ms(b"GET /m.codee?v=1?t=23 HTTP/1.1\r\n\r\n"), 23)
        cleaned = clean_streams.clean(b"GET /m.codee?v=1?t=23 HTTP/1.1\r\nHost: x\r\n\r\n", "up", None)[0]
        self.assertIsNone(captured_ms(cleaned))
        for head in (b"GET /m.codee HTTP/1.1\r\n\r\n", b"GET /m.codee?v=1 HTTP/1.1\r\n\r\n",
                     b"GET /m.codee?v=1?t= HTTP/1.1\r\n\r\n", b"GET /m.codee? HTTP/1.1\r\nX: ?\xff\r\n\r\n",
                     b"GET /m.codee?v=1\xff HTTP/1.1\r\n\r\n"):
            with self.assertRaises(AssertionError):
                captured_ms(head)

    def test_real_heads(self):
        """The tool's head equals each captured head, with that capture's own t, v and (masked) host. The cleaned copies
        of the captures have no query, so there this skips and scripts/gate.py runs it on the originals."""
        import glob
        streams = work_dir("captures") / "streams"
        cfg_file = mystical.default_config()
        if not streams.is_dir() or not cfg_file.is_file():
            self.skipTest("no captures or Game.json in the work folder")
        real = json.loads(cfg_file.read_text(encoding="utf-8"))
        heads = []
        for f in sorted(glob.glob(str(streams / "*" / "*10000_up.bin"))):
            data = Path(f).read_bytes()
            if b"mystical.codee" in data and data.startswith(b"GET "):
                heads.append(data.split(b"\r\n\r\n")[0] + b"\r\n\r\n")
        if not heads:
            self.skipTest("no captured startup-file requests")
        times = [captured_ms(head) for head in heads]
        if None in times:
            self.skipTest("the query of a captured head is filled: a cleaned copy of the captures (tools.clean_streams)")
        mask = lambda h: re.sub(rb"\r\nHost: [^\r]*", b"\r\nHost: X", h)
        same = 0
        for head, t in zip(heads, times):
            srv = Loopback(http_reply(b""))
            self.addCleanup(srv.close)
            cfg = dict(real, cdn_list=[f"http://127.0.0.1:{srv.port}/"])
            req = mystical.build_request(cfg, now=(t + 0.5) / 1000)
            try:
                mystical.send(req)
            except mystical.FetchError:
                pass  # the canned reply is empty; only the bytes sent matter here
            same += mask(srv.heads[0]) == mask(head)
        print(f"tool head equals captured head: {same} of {len(heads)}")
        self.assertEqual(same, len(heads))


if __name__ == "__main__":
    unittest.main()
