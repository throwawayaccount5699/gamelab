"""The startup-file HTTP answer (gamelab.server.startup, OfflineServer): synthetic bytes, no game data."""
import asyncio
import tempfile
import unittest
from pathlib import Path

from gamelab import wire
from gamelab.paths import InsideRepoError, REPO_ROOT
from gamelab.server import startup
from gamelab.server.offline import OfflineServer

from tests.test_server import KEY, SIGN_KEY, client_frame, parse_dn
from gamelab.framing import Framing
from gamelab.server.offline import FRAMING

PATH = "/mystical/xx/mystical.codee"
BODY = bytes(range(256)) * 5
HEAD = "GET /mystical/xx/mystical.codee?v=1?t=2 HTTP/1.1\r\nHost: h\r\nAccept: */*\r\nAccept-Encoding: gzip\r\n\r\n"


def split(raw):
    head, _, body = raw.partition(b"\r\n\r\n")
    return head.decode("ascii"), body


class Run:
    """One server on a loopback port; `chunks` are written one per connection and everything read until close."""

    def __init__(self, startup_arg, **kw):
        self.srv = OfflineServer(KEY, sign_key=SIGN_KEY, startup=startup_arg, **kw)
        self.srv.log_path = None
        self.logs = []
        self.closed = []  # per connection: did the server close it (EOF) rather than leave it idle
        self.srv._log = self.logs.append

    async def talk(self, writes, port, pause=0.05):
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        out = b""
        try:  # to EOF (the server closes after an HTTP answer); a gate connection stays open, so stop when idle
            for w in writes:
                writer.write(w)
                await writer.drain()
                await asyncio.sleep(pause)
            while chunk := await asyncio.wait_for(reader.read(65536), 0.5):
                out += chunk
            self.closed.append(True)
        except asyncio.TimeoutError:
            self.closed.append(False)
        except (ConnectionResetError, BrokenPipeError):  # the server hung up while we still sent (Linux resets)
            self.closed.append(True)
        writer.close()
        return out

    def go(self, *conns):
        async def main():
            server = await self.srv.start("127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            res = await asyncio.gather(*(self.talk(c, port) for c in conns))
            server.close()
            await server.wait_closed()
            return res
        return asyncio.run(main())


def served(*conns, **kw):
    return Run((PATH, BODY), **kw).go(*conns)


class CodePathTests(unittest.TestCase):
    def test_region_branch(self):
        self.assertEqual(startup.code_path({"region": "xx"}), PATH)
        self.assertEqual(startup.code_path({"region": "xx", "lock_mystical_code": False, "pkgBuildNo": "9"}), PATH)

    def test_locked_branch(self):
        self.assertEqual(startup.code_path({"lock_mystical_code": True, "pkgBuildNo": 123}),
                         "/mystical/compatibility/mystical.123.codee")

    def test_errors(self):
        for cfg in ({}, {"region": ""}, {"lock_mystical_code": True, "region": "xx"},
                    {"lock_mystical_code": True, "pkgBuildNo": ""}):
            with self.assertRaises(ValueError, msg=cfg):
                startup.code_path(cfg)

    def test_is_http(self):
        self.assertTrue(startup.is_http(b"GET /"))
        self.assertFalse(startup.is_http(b"\x00\x00\x01\x00"))
        self.assertFalse(startup.is_http(b"\x01\x00\x00\x00"))
        self.assertFalse(startup.is_http(b""))


class HttpTests(unittest.TestCase):
    def test_exact_path_serves_identical_body(self):
        (raw,) = served([HEAD.encode()])
        head, body = split(raw)
        self.assertTrue(head.startswith("HTTP/1.1 200 OK"))
        self.assertIn(f"Content-Length: {len(BODY)}", head)
        self.assertIn("Content-Type: application/octet-stream", head)
        self.assertIn("Connection: close", head)
        self.assertNotIn("Content-Encoding", head)
        self.assertEqual(body, BODY)

    def test_server_closes_after_answer(self):
        run = Run((PATH, BODY))
        run.go([HEAD.encode()])
        self.assertEqual(run.closed, [True])

    def test_range_is_ignored(self):
        h = HEAD.replace("\r\n\r\n", "\r\nRange: bytes=5-9\r\n\r\n")
        head, body = split(served([h.encode()])[0])
        self.assertTrue(head.startswith("HTTP/1.1 200 OK"))
        self.assertEqual(body, BODY)

    def test_head_split_across_two_writes(self):
        raw = HEAD.encode()
        head, body = split(served([raw[:1], raw[1:]])[0])
        self.assertTrue(head.startswith("HTTP/1.1 200 OK"))
        self.assertEqual(body, BODY)

    def test_other_paths_404(self):
        for target in ("/x/mystical/xx/mystical.codee", "/mystical/yy/mystical.codee", PATH + "/",
                       "/Mystical/xx/mystical.codee", "/mystical/XX/mystical.codee"):
            h = f"GET {target}?v=1 HTTP/1.1\r\nHost: h\r\n\r\n"
            head, body = split(served([h.encode()])[0])
            self.assertTrue(head.startswith("HTTP/1.1 404"), target)
            self.assertIn("Content-Length: 0", head)
            self.assertEqual(body, b"")

    def test_other_methods_405(self):
        for m in ("POST", "HEAD"):
            h = f"{m} {PATH} HTTP/1.1\r\nHost: h\r\n\r\n"
            head, _ = split(served([h.encode()])[0])
            self.assertTrue(head.startswith("HTTP/1.1 405"), m)

    def test_head_over_limit_closed_with_no_bytes(self):
        big = b"GET " + b"/a" * 5000 + b" HTTP/1.1\r\n" + b"X: y\r\n" * 10
        (raw,) = served([big])
        self.assertEqual(raw, b"")
        big2 = ("GET / HTTP/1.1\r\nX: " + "y" * 9000 + "\r\n\r\n").encode()
        self.assertEqual(served([big2])[0], b"")

    def test_malformed_request_line_closed(self):
        self.assertEqual(served([b"GARBAGE\r\n\r\n"])[0], b"")

    def test_pipelined_second_request_unanswered(self):
        (raw,) = served([(HEAD + HEAD).encode()])
        self.assertEqual(raw.count(b"HTTP/1.1 "), 1)
        self.assertEqual(split(raw)[1], BODY)

    def test_two_connections_at_once(self):
        a, b = served([HEAD.encode()], [HEAD.encode()])
        self.assertEqual((split(a)[1], split(b)[1]), (BODY, BODY))

    def test_log_line(self):
        run = Run((PATH, BODY))
        run.go([HEAD.encode()])
        self.assertTrue(any("http GET /mystical/xx/mystical.codee?v=1?t=2 -> 200 (" in line for line in run.logs))

    def test_unfinished_head_is_closed_after_the_time_limit(self):
        run = Run((PATH, BODY), http_timeout=0.3)
        (raw,) = run.go([b"GET /mystical/xx/my"])
        self.assertEqual((raw, run.closed), (b"", [True]))  # closed by the server, not idle
        self.assertTrue(any("http head not finished within 0.3 s -> closed" in line for line in run.logs), run.logs)

    def test_a_slow_trickle_does_not_extend_the_limit(self):
        run = Run((PATH, BODY), http_timeout=0.3)
        raw = HEAD.encode()
        run.go([raw[:5], raw[5:6], raw[6:7], raw[7:8], raw[8:9], raw[9:10], raw[10:11]])
        self.assertTrue(any("not finished within" in line for line in run.logs), run.logs)

    def test_client_reset_while_the_body_is_sent_is_logged_not_answered(self):
        from tools import srv_run

        class Reader:
            async def read(self, n):
                raise AssertionError("head is complete")

        class Writer:
            def write(self, data):
                pass

            async def drain(self):
                raise ConnectionResetError(54, "reset")

        srv = OfflineServer(KEY, startup=(PATH, BODY))
        logs = []
        srv._log = logs.append
        session = type("S", (), {"id": 7})()
        asyncio.run(srv._http(Reader(), Writer(), session, HEAD.encode()))
        self.assertEqual(len(logs), 1)
        self.assertIn("http GET /mystical/xx/mystical.codee?v=1?t=2 -> client reset", logs[0])
        s = srv_run.summary(logs[0])
        self.assertEqual((s["http_requests"], s["http_served"]), (1, 0))

    def test_no_startup_closes_and_gate_still_works(self):
        run = Run(None)
        sdk = wire.f_str(3, "platform-token")
        frame = Framing(FRAMING).encode(client_frame(11, 1, sdk, 1, signed=True))
        http, gate = run.go([HEAD.encode()], [frame])
        self.assertEqual(http, b"")
        self.assertTrue(any("closed (no startup file)" in line for line in run.logs))
        frames = Framing(FRAMING).feed(gate)
        self.assertEqual(len(frames), 1)
        self.assertEqual(parse_dn(frames[0][1])[1][1], 1)

    def test_gate_sequence_with_startup_configured(self):
        from tests.test_server import OfflineServerTests

        class WithStartup(OfflineServerTests):
            pass

        orig = OfflineServer.__init__

        def init(self, *a, **kw):
            kw.setdefault("startup", (PATH, BODY))
            orig(self, *a, **kw)

        OfflineServer.__init__ = init
        try:
            t = WithStartup("test_connection_sequence")
            res = unittest.TestResult()
            t.run(res)
        finally:
            OfflineServer.__init__ = orig
        self.assertEqual((res.testsRun, res.errors, res.failures), (1, [], []))


class LoadFileTests(unittest.TestCase):
    def test_load_ok_missing_empty_over_limit(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.bin"
            f.write_bytes(b"abc")
            self.assertEqual(startup.load_file(f), b"abc")
            with self.assertRaises(ValueError):
                startup.load_file(f, max_size=2)
            f.write_bytes(b"")
            with self.assertRaises(ValueError):
                startup.load_file(f)
            with self.assertRaises(ValueError):
                startup.load_file(Path(d) / "missing")

    def test_inside_repository_refused(self):
        with self.assertRaises(InsideRepoError):
            startup.load_file(REPO_ROOT / "pyproject.toml")


if __name__ == "__main__":
    unittest.main()
