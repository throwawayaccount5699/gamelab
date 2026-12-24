"""tools.plain_streams on synthetic streams (test addresses are in 192.0.2.0/24)."""
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from tests.test_capture_coverage import KEY, UP_LOGIN, body, stream
from tools import plain_streams as ps

SDK = "192.0.2.10"
OTHER = "192.0.2.20"


def req(line, *headers):
    return ("\r\n".join([line, *headers]) + "\r\n\r\n").encode("latin-1")


def sname(num, addr, port):
    return f"{num:03d}_10.0.2.15.50000-{addr}.{port}_up.bin"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.n = 0

    def folder(self, name="a"):
        d = self.root / name
        d.mkdir(exist_ok=True)
        return d

    def put(self, d, up, dn=b"", addr=SDK, port=80):
        self.n += 1
        name = sname(self.n, addr, port)
        (d / name).write_bytes(up)
        (d / name.replace("_up", "_dn")).write_bytes(dn)
        return name

    def measure(self, *dirs):
        return ps.measure(list(dirs), KEY)

    def count(self, r, label):
        return sum(n for (lb, _), n in r.labels.items() if lb == label)


class Labels(Case):
    def test_rules(self):
        h = ps.http_label
        self.assertEqual(h(req("POST /a/b HTTP/1.1", "User-Agent: lim-1.2.3.4")), "chat-sdk-http")
        self.assertEqual(h(req("POST /a HTTP/1.1", "user-agent: lim-1")), "chat-sdk-http")
        self.assertEqual(h(req("POST /a HTTP/1.1", "USER-AGENT: lim-1")), "chat-sdk-http")
        self.assertIsNone(h(req("POST /a HTTP/1.1", "User-Agent: limx-1")))
        self.assertIsNone(h(req("POST /a HTTP/1.1", "User-Agent: Lim-1")))
        self.assertEqual(h(req("GET /x/y.codee?v=1?t=2 HTTP/1.1")), "startup-step-2")
        for line in ("GET /x.code HTTP/1.1", "GET /x.codee.txt HTTP/1.1", "POST /x.codee HTTP/1.1"):
            self.assertIsNone(h(req(line)))
        self.assertEqual(h(req("GET / HTTP/1.1", "User-Agent: Dalvik/2.1.0 (Linux; U; Android 12)")), "android-java")
        self.assertEqual(h(req("GET /x.codee HTTP/1.1", "User-Agent: lim-1")), "chat-sdk-http")
        self.assertEqual(h(req("GET /x.codee HTTP/1.1", "User-Agent: Dalvik/2.1.0")), "startup-step-2")

    def test_malformed(self):
        self.assertIsNone(ps.http_label(req("GET /x")))
        self.assertIsNone(ps.http_label(req("GET /x HTTP/1.1", "X-Y: \xe9\xff\x80", "User-Agent: nope")))
        self.assertIsNone(ps.http_label(b"\xff\xfe\x80"))
        self.assertIsNone(ps.http_label(b""))

    def test_down_only_and_malformed_streams_unattributed(self):
        d = self.folder()
        self.put(d, b"", b"HTTP/1.1 200 OK\r\n\r\n")
        self.put(d, req("GET /x", "User-Agent: lim-1") + b"HTTP/1.1")
        r = self.measure(d)
        self.assertEqual(sum(r.unattributed.values()), 2)
        self.assertEqual(sum(r.labels.values()), 0)


class Links(Case):
    def sdk(self, d):
        self.put(d, req("POST /p HTTP/1.1", "User-Agent: lim-1"), addr=SDK)

    def test_link_sides(self):
        d = self.folder()
        self.sdk(d)
        self.put(d, b"a" * 16 + b"\xff", b"b" * 24, addr=SDK, port=8012)  # 17: not a multiple of 8
        self.put(d, b"\xff" * 16, b"b" * 24, addr=SDK, port=8012)
        self.put(d, b"", b"\xff" * 16, addr=SDK, port=8012)
        self.put(d, b"\xff" * 15, b"", addr=SDK, port=8012)
        self.put(d, b"\xff" * 16, b"", addr=OTHER, port=8012)
        r = self.measure(d)
        self.assertEqual(self.count(r, "chat-sdk-link"), 2)
        self.assertEqual(dict(r.unattributed), {("other", 8012): 3})

    def test_across_folders(self):
        a, b = self.folder("a"), self.folder("b")
        self.sdk(a)
        self.put(b, b"\xff" * 8, b"", addr=SDK, port=8012)
        self.assertEqual(sum(self.measure(a, b).unattributed.values()), 0)
        r = self.measure(b)
        self.assertEqual(dict(r.unattributed), {("other", 8012): 1})

    def test_classifier_other_example_without_sdk(self):
        d = self.folder()
        self.put(d, b"\xff\xff\xff\xff junk", b"\xff\xff\xff\xff", addr=SDK, port=8012)
        self.assertEqual(dict(self.measure(d).unattributed), {("other", 8012): 1})

    def test_tls_empty_gate_not_counted(self):
        d = self.folder()
        self.put(d, b"\x16\x03\x01\x00", b"\x16\x03\x03", port=443)
        self.put(d, b"", b"", port=443)
        self.put(d, stream(body(UP_LOGIN)), b"", port=443)
        r = self.measure(d)
        self.assertEqual((sum(r.labels.values()), sum(r.unattributed.values())), (0, 0))


class Privacy(Case):
    def test_no_leaks_and_stable(self):
        d = self.folder()
        name = self.put(d, req("POST /secret/path HTTP/1.1", "User-Agent: lim-1"), addr=SDK)
        self.put(d, b"\xff" * 8, b"", addr=SDK, port=8012)
        r = self.measure(d)
        text = repr(r) + "\n".join(ps.render(r))
        for s in (SDK, name, name[:3], "secret", "/secret/path"):
            self.assertNotIn(s, text)
        self.assertEqual(ps.render(r), ps.render(self.measure(d)))

    def test_render_shape(self):
        d = self.folder()
        self.put(d, req("POST /a HTTP/1.1", "User-Agent: lim-1"))
        self.put(d, req("GET /q.codee HTTP/1.1"), addr="10.0.2.2", port=10000)
        self.put(d, req("GET / HTTP/1.1"), port=8080)
        lines = ps.render(self.measure(d))
        self.assertEqual(lines, [
            "plain streams: 3 in 1 capture folders",
            "  chat-sdk-http 1 (port 80: 1; 1 distinct requests)",
            "  chat-sdk-link 0",
            "  startup-step-2 1 (port 10000: 1; to the host machine: 1)",
            "  android-java 0",
            "  unattributed 1 (http port 8080: 1)",
            "2 of 3 plain streams attributed"])


class Command(Case):
    def run_main(self, work):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ps.main(["--work", str(work)])
        return code, out.getvalue(), err.getvalue()

    def make(self, key=True):
        d = self.root / "captures" / "streams" / "a"
        d.mkdir(parents=True)
        if key:
            (self.root / "keys").mkdir()
            (self.root / "keys" / "request.key").write_bytes(KEY)
        return d

    def test_main(self):
        d = self.make()
        self.put(d, req("POST /a HTTP/1.1", "User-Agent: lim-1"))
        code, out, _ = self.run_main(self.root)
        self.assertEqual((code, out.splitlines()[-1]), (0, "1 of 1 plain streams attributed"))
        self.put(d, req("GET / HTTP/1.1"))
        code, out, _ = self.run_main(self.root)
        self.assertEqual((code, out.splitlines()[-1]), (1, "1 of 2 plain streams attributed"))

    def test_missing(self):
        code, _, err = self.run_main(self.root)
        self.assertEqual((code, bool(err)), (1, True))
        self.make(key=False)
        code, _, err = self.run_main(self.root)
        self.assertEqual((code, bool(err)), (1, True))

    def test_none_plain(self):
        self.make()
        code, out, _ = self.run_main(self.root)
        self.assertEqual((code, out.splitlines()[-1]), (0, "0 of 0 plain streams attributed"))


if __name__ == "__main__":
    unittest.main()
