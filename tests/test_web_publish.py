"""gamelab.web.publish and its commands (WEB-15), with a made-up copy, made-up keys and a wrangler that is a stand-in."""
import contextlib
import io
import json
import os
import re
import signal
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (its guard)
from gamelab import vault
from gamelab.paths import REPO_ROOT
from gamelab.web import export, publish
from tools import web

HOST = "stages.site.example"
PREFIX = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
ACCOUNT, DATABASE_ID = "ab12" * 8, "01234567-89ab-cdef-0123-456789abcdef"
TOKEN = "made-up_token-of-the-tests-0123"
PHRASE = "made up words for a test"
ONE, TWO = "3c" * 32, "5a" * 32
DIGEST = "d" * 64
TEMPLATE = """// a comment with "quotes"
{
  "name": "stage-browser", // the Worker
  "account_id": "@ACCOUNT_ID@",
  "main": "@REPOSITORY@/hosting/worker/src/index.mjs",
  "workers_dev": false,
  "routes": [{ "pattern": "@SITE_HOST@", "custom_domain": true }],
  "assets": { "directory": "./assets", "run_worker_first": true },
  "d1_databases": [{ "database_id": "@DATABASE_ID@" }],
  "link": "https://site.example/a", // not a comment
  "vars": { "SITE_HOST": "@SITE_HOST@", "ASSET_PREFIX": "@ASSET_PREFIX@" }
}
"""


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.work, self.hosting = self.base / "work", self.base / "repo" / "hosting"
        (self.work / "keys").mkdir(parents=True)
        (self.hosting / "worker" / "node_modules" / "@simplewebauthn" / "server").mkdir(parents=True)
        (self.hosting / "wrangler.template.jsonc").write_text(TEMPLATE)
        self.tool = self.hosting / "wrangler"
        self.program = self.tool / "node_modules" / ".bin" / "wrangler"
        for path, text in ((self.program, ""), (self.tool / "package-lock.json", "{}"),
                           (self.tool / "package.json", '{"dependencies": {"wrangler": "4.177.0"}}'),
                           (self.tool / "node_modules" / "wrangler" / "package.json", '{"version": "4.177.0"}'),
                           (self.base / "bin" / ("node.exe" if os.name == "nt" else "node"), "")):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            path.chmod(0o755)
        self.asked = mock.Mock(return_value=PHRASE)  # the question for the passphrase, in a store of a temporary home
        for p in (mock.patch.dict(os.environ, {"PATH": f"{self.base / 'bin'}{os.pathsep}{os.environ['PATH']}", "HOME": str(self.base / "home")}),
                  mock.patch.object(publish, "HOSTING", self.hosting, create=True), mock.patch.object(vault, "typed", self.asked),
                  mock.patch.dict(vault.COST, n=2 ** 4)):
            p.start()
            self.addCleanup(p.stop)
        self.sealed = self.base / "home" / ".config" / "gamelab-ship" / "cloudflare.token"
        self.store(TOKEN)
        self.addCleanup(publish.stored_token.cache_clear)
        for name, text in (("site.host", HOST), ("site.prefix", PREFIX), ("cloudflare.account", ACCOUNT), ("cloudflare.database", DATABASE_ID),
                           ("site.cipher", f"1 {ONE}")):
            self.key(name, text)
        self.out = self.work / "hosting"
        self.said, self.calls = [], []
        self.copy()

    def store(self, token):
        vault.store("cloudflare", PHRASE, token)
        publish.stored_token.cache_clear()

    def key(self, name, text):
        (self.work / "keys" / name).write_text(text + "\n")

    def copy(self, prefix=PREFIX, keys=None, changed=b""):
        """A finished export of three files, written with the last key."""
        import shutil
        shutil.rmtree(self.out / "assets", ignore_errors=True)
        key = (keys or export.read_cipher(self.work))[-1]
        for name, plain in (("p/000.bin", export.pack_bytes({})), ("p/001.bin", export.pack_bytes({}) + changed), (f"f/{DIGEST}", b"picture")):
            path = self.out / "assets" / prefix / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(export.seal(name, plain, key))
        (self.out / "state.json").write_text(json.dumps({"prefix": prefix, "lore": None}))

    def secrets(self):
        """Every text that must not get out, as it is and in capitals."""
        keys = [v for m in (ONE, TWO) for k in [export.cipher_key(1, bytes.fromhex(m))] for v in (k.master.hex(), k.file.hex(), k.nonce.hex())]
        found = [HOST, PREFIX, ACCOUNT, DATABASE_ID, TOKEN, DIGEST, "p/000.bin", "p/001.bin", *keys]
        return [form for v in found for form in (v, v.upper())]

    def clean(self, text):
        for value in self.secrets():
            self.assertNotIn(value, text)

    def runner(self, code=0, out="", err=""):
        def run(argv, stdin, env, cwd):
            self.calls.append((argv, stdin, env, cwd))
            return publish.Ran(code, out, err)
        return run

    def publish(self, runner=None, **kw):
        publish.publish(self.work, hosting=self.hosting, runner=runner or self.runner(), say=self.said.append, **kw)

    def refused(self, why, code=1, **kw):
        with self.assertRaisesRegex(publish.PublishError, why) as got:
            self.publish(**kw)
        self.assertEqual(got.exception.code, code)
        self.clean(str(got.exception))
        self.assertEqual(self.calls, [])


class Publish(Base):
    def test_the_copy_is_deployed_with_the_file_keys_on_standard_input(self):
        self.key("site.cipher", f"1 {ONE}\n2 {TWO}")
        self.publish()
        [(argv, stdin, env, cwd)] = self.calls
        self.assertEqual(argv, [str(self.program), "deploy", "--secrets-file", "/dev/stdin", "--config", "wrangler.jsonc"])
        self.assertEqual(cwd, self.out.resolve())
        doc = json.loads(stdin)
        self.assertEqual(json.loads(doc.pop("ASSET_KEYS")), {str(i): export.cipher_key(i, bytes.fromhex(m)).file.hex() for i, m in ((1, ONE), (2, TWO))})
        self.assertEqual(doc, {})
        self.assertEqual(env.pop("CLOUDFLARE_API_TOKEN"), TOKEN)
        self.clean(json.dumps([argv, env]))
        self.assertEqual((env["WRANGLER_WRITE_LOGS"], env["WRANGLER_SEND_METRICS"], env["WRANGLER_LOG_PATH"]), ("false", "false", "wrangler-logs"))
        config = json.loads((self.out / "wrangler.jsonc").read_text())
        self.assertEqual((config["vars"], config["link"]), ({"SITE_HOST": HOST, "ASSET_PREFIX": PREFIX}, "https://site.example/a"))
        self.assertEqual(self.said, ["publish: 3 files, 3 new or changed since the last publish, 0.0 MiB", "deployed: 3 files, 2 keys"])

    def test_only_changed_files_count_the_next_time(self):
        self.publish()
        self.publish()
        self.copy(changed=b"x")
        self.publish()
        self.assertEqual([s.split(",")[1] for s in self.said if s.startswith("publish")],
                         [f" {n} new or changed since the last publish" for n in (3, 0, 1)])

    def test_a_dry_run_prints_counts_and_starts_nothing(self):
        self.publish(dry_run=True)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.said, ["publish: 3 files, 3 new or changed since the last publish, 0.0 MiB", "dry run: nothing uploaded"])
        self.assertEqual(self.asked.call_count, 0)
        self.assertFalse((self.out / "published.json").exists())

    def test_a_missing_or_wrong_file_exits_2_and_names_it(self):
        for name, wrong in (("site.host", "https://x"), ("cloudflare.account", "x"), ("cloudflare.database", "x"),
                            ("site.prefix", "x"), ("site.cipher", "x")):
            path = self.work / "keys" / name
            good = path.read_text()
            path.write_text(wrong)
            with self.subTest(name):
                self.refused(name, 2)
                path.unlink()
                if name.startswith("site.") and name != "site.host":
                    self.refused(name, 1)  # the export's own names for "not set": the copy is refused
                else:
                    self.refused(f"{name} is missing", 2)
            path.write_text(good)

    def test_the_token_comes_from_the_store_and_is_asked_once(self):
        self.publish()
        self.assertEqual((self.calls[0][2]["CLOUDFLARE_API_TOKEN"], self.asked.call_count), (TOKEN, 1))
        self.calls.clear()
        self.asked.reset_mock()
        publish.stored_token.cache_clear()  # another command
        publish.takedown(self.work, database=True, hosting=self.hosting, runner=self.runner(), say=self.said.append)
        self.assertEqual(([c[2]["CLOUDFLARE_API_TOKEN"] for c in self.calls], self.asked.call_count), ([TOKEN] * 2, 1))

    def test_a_plain_token_file_is_not_read(self):
        self.key("cloudflare.token", "another-made-up-token-0123")
        self.publish()
        self.assertEqual(self.calls[0][2]["CLOUDFLARE_API_TOKEN"], TOKEN)

    def test_without_a_stored_token_nothing_starts_and_nothing_is_asked(self):
        self.key("cloudflare.token", TOKEN)
        self.sealed.unlink()
        for kw in ({}, {"dry_run": True}):
            self.refused("no token of Cloudflare is stored: the maintainer runs scripts/vault.py put cloudflare", 2, **kw)
        self.assertEqual(self.asked.call_count, 0)

    def test_a_stored_token_that_cannot_be_used_is_refused(self):
        self.store("a.b")
        self.refused("does not have the form of a token of Cloudflare", 2)
        self.store(TOKEN)
        self.asked.side_effect = vault.Refused("there is no terminal to type at")
        self.refused("no terminal", 5)
        self.asked.reset_mock(side_effect=True)
        self.sealed.chmod(0o644)
        self.refused("mode 0644", 5)
        self.assertEqual(self.asked.call_count, 0)

    def test_a_wrangler_that_is_not_the_locked_one_is_never_started(self):
        for path, text, why in ((self.tool / "package-lock.json", None, "package-lock.json is missing"), (self.program, None, "npm ci --ignore-scripts --prefix"),
                                (self.tool / "node_modules" / "wrangler" / "package.json", '{"version": "4.177.1"}', "not installed as"),
                                (self.tool / "node_modules" / "wrangler" / "package.json", None, "not installed as")):
            good = path.read_text()
            path.write_text(text) if text else path.unlink()
            with self.subTest(why, text=text):
                self.refused(why, 2)
                self.refused(why, 2, dry_run=True)
            path.write_text(good)

    def test_the_real_pin_is_one_exact_version(self):
        doc = json.loads((REPO_ROOT / "hosting" / "wrangler" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(list(doc["dependencies"]), ["wrangler"])
        self.assertRegex(doc["dependencies"]["wrangler"], r"^[0-9]+\.[0-9]+\.[0-9]+$")
        lock = REPO_ROOT / "hosting" / "wrangler" / "package-lock.json"
        self.assertTrue(lock.is_file(), "npm install --package-lock-only --ignore-scripts --prefix hosting/wrangler")
        packages = json.loads(lock.read_text(encoding="utf-8"))["packages"]
        self.assertEqual(packages["node_modules/wrangler"]["version"], doc["dependencies"]["wrangler"])
        for name, p in packages.items():
            if name:
                self.assertTrue(p["resolved"].startswith("https://registry.npmjs.org/") and p["integrity"].startswith("sha512-"), name)

    def test_the_setup_applies_the_schema_after_it_made_the_database(self):
        text = (REPO_ROOT / "docs" / "web" / "README.md").read_text(encoding="utf-8")
        self.assertRegex(text, r"d1 create stage-browser-gate\b[^\n]*\n[^\n]*d1 execute stage-browser-gate --remote --yes --file hosting/schema\.sql")
        self.assertTrue((REPO_ROOT / "hosting" / "schema.sql").is_file())

    def test_nothing_names_npx(self):
        for name in ("gamelab/web/publish.py", "hosting/after-deploy.md", "docs/web/README.md", "docs/design.md"):
            self.assertNotRegex((REPO_ROOT / name).read_text(encoding="utf-8"), r"npx[^\n]*wrangler", name)

    def test_a_copy_of_the_zero_folder_or_the_zero_key_is_refused(self):
        self.key("site.prefix", export.NO_PREFIX)
        self.copy(prefix=export.NO_PREFIX)
        self.refused("site.prefix is missing or all zeros")
        self.key("site.prefix", PREFIX)
        self.copy(keys=[export.ZERO_KEY])
        self.refused("cannot be opened")
        (self.work / "keys" / "site.cipher").unlink()
        self.refused("site.cipher is missing")

    def test_a_copy_that_is_not_whole_is_refused(self):
        self.key("site.cipher", f"2 {TWO}")
        self.refused("the key 1, which is not in")
        self.key("site.cipher", f"1 {ONE}")
        (self.out / "assets" / ".DS_Store").write_bytes(b"x")
        self.refused("another folder name")
        (self.out / "assets" / ".DS_Store").unlink()
        (self.out / "assets" / PREFIX / "p" / "002.bin").write_bytes(export.pack_bytes({}))
        self.refused("cannot be opened")

    def test_a_config_that_is_not_ours_is_refused(self):
        for old, new, why in (('"stage-browser"', '"another"', "another Worker"), ("@SITE_HOST@", "@OTHER@", "OTHER"), ("{\n", "", "cannot be read"),
                              ('"run_worker_first": true', '"run_worker_first": ["/x"]', "without the Worker"),
                              ('"workers_dev": false', '"workers_dev": true', "second address")):
            (self.hosting / "wrangler.template.jsonc").write_text(TEMPLATE.replace(old, new, 1))
            with self.subTest(new):
                self.refused(why, 2)
        (self.hosting / "wrangler.template.jsonc").write_text(TEMPLATE)
        (self.hosting / "worker" / "node_modules" / "@simplewebauthn" / "server").rmdir()
        self.refused("npm ci", 2)

    def test_the_real_template_is_filled(self):
        if not (REPO_ROOT / "hosting" / "wrangler.template.jsonc").is_file():
            self.skipTest("the Worker's template is not in this tree")
        (self.hosting / "wrangler.template.jsonc").write_bytes((REPO_ROOT / "hosting" / "wrangler.template.jsonc").read_bytes())
        self.publish()
        text = (self.out / "wrangler.jsonc").read_text()
        self.assertNotIn("@", text.replace("wrangler@", ""))
        self.assertIn(PREFIX, text)

    LEAK = (f"\x1b[32m+ /{PREFIX}/p/000.bin\x1b[0m\n + /{PREFIX}/f/{DIGEST}\nenv.ASSET_PREFIX (\"{PREFIX}\")\nSITE_HOST {HOST.upper()} www.{HOST}\n"
            f"{TOKEN} {ACCOUNT} {DATABASE_ID}\ncut {PREFIX[:20]}... p\x1b[1m/001.bin\n"
            + "\n".join(v for m in (ONE, TWO) for k in [export.cipher_key(1, bytes.fromhex(m))] for v in (k.master.hex(), k.file.hex().upper(), k.nonce.hex())))

    def test_what_wrangler_says_is_neither_printed_nor_kept(self):
        self.key("site.cipher", f"1 {ONE}\n2 {TWO}")
        self.publish(self.runner(out=self.LEAK, err=f"done https://{HOST}/p/000.bin"))
        log = (self.out / "publish.log").read_text()
        self.clean("\n".join(self.said) + log)
        self.assertNotIn(PREFIX[:20], log)
        self.assertIn("done https://DOMAIN/FILE", log)

    def test_a_failure_of_wrangler_shows_its_last_line_only(self):
        with self.assertRaisesRegex(publish.PublishError, r"wrangler ended with 7: no right for HEX at DOMAIN \(more in WORK/hosting/publish.log\)") as got:
            self.publish(self.runner(7, self.LEAK, f"no right for {ACCOUNT} at {HOST}\n\n"))
        self.assertEqual(got.exception.code, 1)
        self.clean(str(got.exception) + "\n".join(self.said) + (self.out / "publish.log").read_text())
        self.assertFalse((self.out / "published.json").exists())
        with self.assertRaisesRegex(publish.PublishError, "it said nothing"):
            self.publish(self.runner(1))

    def test_private_files_have_mode_600_and_nothing_else_stays(self):
        def run(argv, stdin, env, cwd):
            for name in ("wrangler-logs", ".wrangler/tmp", "wrangler-cache"):
                (cwd / name).mkdir(parents=True)
                (cwd / name / "x").write_text(PREFIX)
            return publish.Ran(0, "", "")
        self.publish(run)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["assets", "publish.log", "published.json", "state.json", "wrangler.jsonc"])
        if os.name != "nt":
            for name in ("publish.log", "published.json", "wrangler.jsonc"):
                self.assertEqual(stat.S_IMODE((self.out / name).stat().st_mode), 0o600, name)


class Keys(Base):
    def test_a_new_key_is_the_next_and_the_first_is_1(self):
        path = self.work / "keys" / "site.cipher"
        inode = path.stat().st_ino
        self.assertEqual(publish.add_key(self.work), 2)
        keys = export.read_cipher(self.work)
        self.assertEqual(([k.id for k in keys], keys[0].master.hex()), ([1, 2], ONE))
        self.assertNotEqual(path.stat().st_ino, inode)  # replaced as a whole
        path.unlink()
        self.assertEqual(publish.add_key(self.work), 1)
        [first] = export.read_cipher(self.work)
        self.assertNotIn(first.master, (bytes(32), keys[1].master))
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.key("site.cipher", f"255 {ONE}")
        with self.assertRaisesRegex(publish.PublishError, "no id left"):
            publish.add_key(self.work)

    def test_an_error_while_writing_leaves_the_old_keys(self):
        with mock.patch("os.replace", side_effect=OSError), self.assertRaises(OSError):
            publish.add_key(self.work)
        self.assertEqual([p.name for p in (self.work / "keys").glob("site.cipher*")], ["site.cipher"])
        self.assertEqual([k.master.hex() for k in export.read_cipher(self.work)], [ONE])

    def test_old_keys_are_forgotten_only_when_the_published_files_no_longer_need_them(self):
        path = self.work / "keys" / "site.cipher"
        self.publish()
        self.key("site.cipher", f"1 {ONE}\n2 {TWO}")
        before = path.read_bytes()
        self.calls.clear()
        self.refused("3 stored files still carry an older key", forget=True)
        self.copy()
        self.refused("is not the published one", forget=True)
        self.assertEqual(path.read_bytes(), before)
        self.publish()
        self.calls.clear()
        self.publish(forget=True, dry_run=True)
        self.assertEqual((path.read_bytes(), self.calls), (before, []))
        self.publish(forget=True)
        self.assertEqual(path.read_text(), f"2 {TWO}\n")
        self.assertEqual(json.loads(json.loads(self.calls[0][1])["ASSET_KEYS"]), {"2": export.cipher_key(2, bytes.fromhex(TWO)).file.hex()})


@unittest.skipIf(os.name == "nt", "a stand-in for wrangler is a script")
class Child(Base):
    """The real call, with a program in wrangler's place that writes down what it was given."""

    def program_is(self, body):
        self.program.write_text(f"#!{sys.executable}\nimport json, os, sys, time\n{body}\n")
        return mock.patch.dict(os.environ, {"WRANGLER_OUTPUT_FILE_PATH": "x", "SECRET": ONE})

    def test_the_child_gets_the_secret_on_its_input_and_nothing_else(self):
        seen = self.base / "seen.json"
        with self.program_is(f"json.dump([sys.argv, dict(os.environ), sys.stdin.read()], open({str(seen)!r}, 'w')); print({PREFIX!r}); sys.exit(3)"), \
                self.assertRaisesRegex(publish.PublishError, "ended with 3: HEX"):
            self.publish(publish.run)
        argv, env, stdin = json.loads(seen.read_text())
        self.assertIn(export.cipher_key(1, bytes.fromhex(ONE)).file.hex(), stdin)
        self.assertEqual(env.pop("CLOUDFLARE_API_TOKEN"), TOKEN)
        self.clean(json.dumps([argv, env]))
        self.assertFalse({"SECRET", "WRANGLER_OUTPUT_FILE_PATH"} & set(env))
        self.no_secret_on_disk()

    def no_secret_on_disk(self):
        file_key = export.cipher_key(1, bytes.fromhex(ONE)).file.hex().encode()
        for p in self.out.rglob("*"):
            if p.is_file():
                self.assertNotIn(file_key, p.read_bytes(), p.name)

    def test_an_interrupt_ends_the_child_and_leaves_no_secret(self):
        pid = self.base / "pid"
        with self.program_is(f"open({str(pid)!r}, 'w').write(str(os.getpid())); time.sleep(60)"):
            def interrupt(*_):
                raise KeyboardInterrupt
            old = signal.signal(signal.SIGALRM, interrupt)
            self.addCleanup(signal.signal, signal.SIGALRM, old)
            signal.setitimer(signal.ITIMER_REAL, 3)
            self.addCleanup(signal.setitimer, signal.ITIMER_REAL, 0)
            with self.assertRaises(KeyboardInterrupt):
                self.publish(publish.run)
        time.sleep(0.1)
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pid.read_text()), 0)
        self.no_secret_on_disk()

    def test_no_node(self):
        with mock.patch.dict(os.environ, {"PATH": str(self.base / "nowhere")}), self.assertRaisesRegex(publish.PublishError, "node cannot be found") as got:
            self.publish(publish.run)
        self.assertEqual(got.exception.code, 2)


class Gate(Base):
    A, B, C = "aaaa1" + "0" * 59, "aaaa2" + "0" * 59, "bbbb" + "0" * 60

    def gate(self, action, ident=None, rows=(), out=None):
        def run(argv, stdin, env, cwd):
            self.calls.append((argv, env))
            return publish.Ran(0, out if out is not None else "\n" + json.dumps([{"results": list(rows), "success": True}]), "")
        publish.gate(self.work, action, ident, hosting=self.hosting, runner=run, say=self.said.append, now=lambda: 1000.5)

    def sql(self):
        for argv, env in self.calls:
            self.assertEqual(argv[:5], [str(self.program), "d1", "execute", "stage-browser-gate", "--remote"])
            self.assertRegex(argv[argv.index("--command") + 1], r"\A[A-Za-z0-9_ (),='*;]+\Z")
        return [argv[argv.index("--command") + 1] for argv, _ in self.calls]

    def test_a_second_invite_kills_the_first_code(self):
        import hashlib
        self.gate("invite")
        self.gate("invite")
        codes = [re.match("code: ([A-Z2-9]{5}-[A-Z2-9]{5}),", s)[1] for s in self.said]
        self.assertNotEqual(*codes)
        for code, sql in zip(codes, self.sql()):
            sha = hashlib.sha256(code.replace("-", "").encode()).hexdigest()
            self.assertEqual(sql, f"INSERT OR REPLACE INTO invites (id, hash, expires, tries) VALUES (1, '{sha}', 1600, 0)")
            self.assertNotIn(code.replace("-", ""), sql)

    def test_an_invite_says_where_the_code_is_typed_and_not_the_domain(self):
        self.gate("invite")
        self.assertRegex(self.said[0], r", for one device, 10 minutes; type it on that device at /auth/register of the site \(sign-in page, "
                                       r'"New device\? Enter a code"\); an older code is dead$')

    def test_the_time_at_the_passphrase_is_not_taken_off_the_code(self):
        clock = [1000]
        self.asked.side_effect = lambda *a, **k: clock.__setitem__(0, clock[0] + 240) or PHRASE
        publish.gate(self.work, "invite", hosting=self.hosting, runner=lambda argv, stdin, env, cwd: self.calls.append((argv, env)) or
                     publish.Ran(0, '[{"results": [], "success": true}]', ""), say=self.said.append, now=lambda: clock[0])
        self.assertIn(", 1840, 0)", self.sql()[0])

    def test_list_and_remove(self):
        rows = [{"id": self.A, "created": 86400, "used": None}, {"id": self.B, "created": 86400, "used": 172800}, {"id": self.C, "created": 1, "used": 2}]
        self.gate("list", rows=rows)
        self.assertEqual(self.said[:2], ["passkeys: 3", "  aaaa10000000  made 1970-01-02 00:00 UTC, last used never"])
        self.calls.clear()
        self.gate("remove", "bbbb", rows)
        self.assertEqual(self.sql()[1], f"DELETE FROM sessions WHERE passkey = '{self.C}'; DELETE FROM passkeys WHERE id = '{self.C}'")
        for ident, code in (("cccc", 1), ("aaaa", 2), ("", 2), ("a'--", 2), ("AAAA", 2), (None, 2)):
            self.calls.clear()
            with self.subTest(ident), self.assertRaises(publish.PublishError) as got:
                self.gate("remove", ident, rows)
            self.assertEqual(got.exception.code, code)
            self.assertFalse(any("DELETE" in s for s in self.sql()))

    def test_revoke_ends_sessions_and_codes(self):
        self.gate("revoke")
        self.assertEqual(self.sql(), ["DELETE FROM sessions; DELETE FROM invites; DELETE FROM challenges"])

    def test_an_answer_that_is_not_understood_is_no_success(self):
        for out in ("", "x", "[", "{}", "[]", '[{"success": false, "results": []}]', '[{"success": true, "results": [{"id": "x"}]}]'):
            with self.subTest(out), self.assertRaisesRegex(publish.PublishError, "not understood"):
                self.gate("list", out=out)


class Takedown(Base):
    def takedown(self, codes=(0, 0), **kw):
        codes = list(codes)

        def run(argv, stdin, env, cwd):
            self.calls.append(argv[1:])
            return publish.Ran(codes.pop(0), "", f"no right for {ACCOUNT}")
        publish.takedown(self.work, hosting=self.hosting, runner=run, say=self.said.append, **kw)

    def test_the_worker_is_deleted_without_a_question_and_without_its_library(self):
        self.publish()
        self.calls.clear()
        (self.hosting / "worker" / "node_modules" / "@simplewebauthn" / "server").rmdir()
        self.takedown()
        self.assertEqual(self.calls, [["delete", "--force", "--config", "wrangler.jsonc"]])
        self.assertEqual(self.said[-1], "taken down: the Worker is deleted, nothing is served any more")
        self.assertFalse((self.out / "published.json").exists())

    def test_the_database_only_when_asked_and_also_when_the_worker_is_gone_already(self):
        gone = [["delete", "--force", "--config", "wrangler.jsonc"],
                ["d1", "delete", "stage-browser-gate", "--skip-confirmation", "--config", "wrangler.jsonc"]]
        self.takedown(database=True)
        self.assertEqual(self.calls, gone)
        self.calls.clear()
        with self.assertRaisesRegex(publish.PublishError, "wrangler ended with 1: no right for HEX .*in Cloudflare's dashboard"):
            self.takedown((1, 0), database=True)
        self.assertEqual(self.calls, gone)

    def test_a_failure_is_no_success(self):
        with self.assertRaisesRegex(publish.PublishError, "wrangler ended with 1: .*look for stage-browser in Cloudflare's dashboard") as got:
            self.takedown((1,))
        self.clean(str(got.exception))
        self.assertEqual(self.said, [])

    def test_only_our_own_worker_whatever_the_template_says(self):
        (self.hosting / "wrangler.template.jsonc").write_text(TEMPLATE.replace('"stage-browser"', '"another"', 1))
        self.takedown()
        self.assertEqual(json.loads((self.out / "wrangler.jsonc").read_text()), {"name": "stage-browser", "account_id": ACCOUNT})
        self.takedown(database=True)
        self.assertEqual(json.loads((self.out / "wrangler.jsonc").read_text())["d1_databases"][0]["database_id"], DATABASE_ID)

    def test_a_file_it_does_not_need_cannot_keep_the_site_up(self):
        import shutil
        keys = self.work / "keys"
        files = [keys / n for n in ("site.host", "cloudflare.database", "site.cipher", "site.prefix")]
        files += [self.tool / "package-lock.json", self.hosting / "wrangler.template.jsonc"]
        for path in files:
            good = path.read_bytes()
            for bad in (None, b"", b"\xff damaged"):
                self.calls.clear()
                path.unlink() if bad is None else path.write_bytes(bad)
                with self.subTest(path.name, bad=bad):
                    self.takedown()
                    self.assertEqual([c[0] for c in self.calls], ["delete"])
                    self.assertNotIn(TOKEN, (self.out / "publish.log").read_text())
            path.write_bytes(good)
        shutil.rmtree(self.out)
        self.calls.clear()
        self.takedown()
        self.assertEqual([c[0] for c in self.calls], ["delete"])

    def test_with_a_value_it_cannot_read_nothing_of_wranglers_text_is_printed(self):
        def run(argv, stdin, env, cwd):
            return publish.Ran(9, Publish.LEAK, f"no right for {ACCOUNT} at {HOST}, {DATABASE_ID}, {TOKEN}")
        for name in ("site.host", "cloudflare.database"):
            path = self.work / "keys" / name
            good = path.read_bytes()
            for bad in (None, b"\xff damaged"):
                path.unlink() if bad is None else path.write_bytes(bad)
                self.said.clear()
                with self.subTest(name, bad=bad), self.assertRaises(publish.PublishError) as got:
                    publish.takedown(self.work, database=True, hosting=self.hosting, runner=run, say=self.said.append)
                shown = str(got.exception) + "\n".join(self.said)
                self.assertIn("wrangler ended with 9 (more in WORK/hosting/publish.log", shown)
                self.assertNotIn("no right", shown)
                self.clean(shown)
                self.assertNotIn(DATABASE_ID[9:23], shown)
                if os.name != "nt":
                    self.assertEqual(stat.S_IMODE((self.out / "publish.log").stat().st_mode), 0o600)
            path.write_bytes(good)

    def test_the_worker_goes_first_when_the_id_of_the_database_is_missing(self):
        (self.work / "keys" / "cloudflare.database").unlink()
        with self.assertRaisesRegex(publish.PublishError, "cloudflare.database is missing"):
            self.takedown(database=True)
        self.assertEqual([c[0] for c in self.calls], ["delete"])
        self.assertIn("taken down", self.said[0])

    def test_a_worker_that_may_still_be_there_is_the_last_word(self):
        for codes, missing in (((1, 1), False), ((1,), True)):
            if missing:
                (self.work / "keys" / "cloudflare.database").unlink()
            self.said.clear()
            with self.subTest(codes), self.assertRaisesRegex(publish.PublishError, "The Worker may still be there"):
                self.takedown(codes, database=True)
            self.assertIn("the database is not deleted either", self.said[-1])

    def test_what_it_does_need_is_named(self):
        for path, why in ((self.work / "keys" / "cloudflare.account", "cloudflare.account is missing"),
                          (self.sealed, "no token of Cloudflare is stored"), (self.program, "wrangler is not installed")):
            aside = path.rename(self.base / "aside")  # it keeps its mode
            with self.subTest(why), self.assertRaisesRegex(publish.PublishError, why) as got:
                self.takedown()
            self.assertEqual((got.exception.code, self.calls), (2, []))
            aside.rename(path)

    def test_a_wrong_passphrase_starts_nothing_and_is_asked_once(self):
        self.asked.return_value = PHRASE + "x"
        with self.assertRaisesRegex(publish.PublishError, "wrong passphrase") as got:
            self.takedown(database=True)
        self.assertEqual((got.exception.code, self.calls, self.said, self.asked.call_count), (5, [], [], 1))

    def test_the_manual_way_is_written_down(self):
        text = (REPO_ROOT / "hosting" / "after-deploy.md").read_text(encoding="utf-8")
        self.assertRegex(text, r"dashboard[^#]*`stage-browser`[^#]*Delete")


class Probe(Base):
    REFUSAL = b"sign in"

    def site(self, **changed):
        """A `get` of a site as it must be; `changed`: {address: (status, headers, body)} as keywords of a dict."""
        def get(host, method, path):
            self.assertEqual(host, HOST)
            self.assertNotIn(PREFIX, path)
            if (method, path) in changed["replies"]:
                got = changed["replies"][method, path]
                if isinstance(got, Exception):
                    raise got
                return got
            plain = {"cache-control": "no-store"}
            if path in publish.OPEN:
                return 200, plain, b'<script src="/static/copy.js" defer>'
            if path == "/auth/register":
                return 200, plain, b"register"
            return 401, plain, self.REFUSAL if method == "GET" else b""
        return get

    def secrets(self):  # the probe asks for a file by its name without the folder
        return [v for v in super().secrets() if v.lower() != "p/000.bin"]

    def probe(self, replies):
        self.said.clear()
        notes = []
        ok = publish.probe(self.work, say=self.said.append, note=notes.append, get=self.site(replies=replies))
        self.notes = notes
        self.clean("\n".join(self.said + notes))
        return ok

    def test_a_site_as_it_must_be(self):
        self.assertTrue(self.probe({}))
        self.assertRegex(self.said[0], r"^probe: (\d+) of \1 requests refused through the domain; 0 cache-eligible; 0 asset paths answer; "
                                       "sign-in page 1 of 1; open pages 2 of 2$")

    def test_the_stage_lines_are_asked_for_as_home_is(self):
        for path in ("/", "/lines"):
            self.assertFalse(self.probe({("GET", path): (200, {"cache-control": "no-store"}, b"a table")}), path)

    def test_a_private_page_that_is_not_refused_ends_with_the_command_that_takes_the_site_down(self):
        no, want = {"cache-control": "no-store"}, "Take the site down now: `.venv/bin/python -m tools.web takedown`"
        for key, reply in ((("GET", "/account"), (200, no, b"x")), (("GET", "/auth/device"), (200, no, b"x")), (("GET", "/account"), (401, no, b"another page")), (("GET", "/p/000.bin"), (404, no, b"")),
                           (("GET", "/account"), (401, {**no, "cf-cache-status": "HIT"}, self.REFUSAL)), (("POST", "/account"), (200, no, b""))):
            with self.subTest(key, status=reply[0]):
                self.assertFalse(self.probe({key: reply}))
                self.assertTrue(self.notes[-1].endswith(want), self.notes)
        for reply in ((503, no, b"x"), (429, {}, b"x"), OSError("x"), (403, {**no, "cf-mitigated": "challenge"}, b"x")):
            with self.subTest(reply):  # nothing private shows
                self.assertFalse(self.probe({("GET", "/account"): reply}))
                self.assertNotIn("takedown", "\n".join(self.notes))
        self.assertFalse(self.probe({("GET", "/lore"): (401, no, self.REFUSAL)}))
        self.assertNotIn("takedown", "\n".join(self.notes))

    def test_the_script_of_cloudflares_bot_protection_makes_no_page_another_one(self):
        no = {"cache-control": "no-store"}

        def page(ray, more=b""):
            return (b"<p>sign in</p><script>(function(){function c(){var b=1;if(b){var d='x';d.innerHTML=\"window.__CF$cv$params={r:'" + ray
                    + b"',t:'MTc5OA=='};var a=2;\"}}if(document.body){c()}})();</script>" + more)
        paths = [*publish.CLOSED, "/p/000.bin"]
        with mock.patch.object(self, "REFUSAL", b"<p>sign in</p>"):
            replies = {("GET", p): (401, no, page(b"a72b%04x" % i)) for i, p in enumerate(paths)}
            self.assertTrue(self.probe(replies), self.notes)
            for body in (page(b"a72b", b"<p>private</p>"), page(b"a72b").replace(b"var a=2", b"</script><p>private</p><script>"),
                         page(b"a72b") + page(b"a72c")):
                self.assertFalse(self.probe({**replies, ("GET", "/account"): (401, no, body)}), body)

    def test_an_address_that_cloudflare_itself_refuses_is_refused(self):
        edge, ours = {"server": "cloudflare", "cf-ray": "-"}, {"server": "cloudflare", "cf-ray": "a72b-XXX"}
        self.assertTrue(self.probe({("GET", "/%2e%2e/account"): (400, edge, b"400")}))
        for path, status, headers in (("/%2e%2e/account", 400, ours), ("/%2e%2e/account", 200, edge), ("/account", 400, edge)):
            self.assertFalse(self.probe({("GET", path): (status, headers, b"x")}), (path, status))

    def test_every_other_answer_fails(self):
        no = {"cache-control": "no-store"}
        for replies in ({("GET", "/account"): (200, no, b"x")}, {("GET", "/account"): (401, no, b"another page")}, {("GET", "/p/000.bin"): (200, no, b"x")},
                        {("GET", "/p/000.bin"): (404, no, b"")}, {("GET", "/account"): (401, {**no, "cf-cache-status": "HIT"}, self.REFUSAL)},
                        {("GET", "/account"): (401, {**no, "cf-cache-status": "MISS"}, self.REFUSAL)}, {("GET", "/account"): (401, {}, self.REFUSAL)},
                        {("GET", "/account"): (403, {**no, "cf-mitigated": "challenge"}, b"x")}, {("GET", "/account"): OSError(HOST)},
                        {("POST", "/account"): (200, no, b"")}, {("GET", "/auth/register"): (404, no, b"")}, {("GET", "/lore"): (401, no, self.REFUSAL)}):
            with self.subTest(replies):
                self.assertFalse(self.probe(replies))
        for status in ("DYNAMIC", "BYPASS"):
            self.assertTrue(self.probe({("GET", "/account"): (401, {**no, "cf-cache-status": status}, self.REFUSAL)}))


class Cli(Base):
    def cli(self, *argv):
        out = io.StringIO()
        os.environ["GAMELAB_WORK_DIR"] = str(self.work)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = web.main(list(argv))
        self.clean(out.getvalue())
        return code, out.getvalue()

    def test_publish_exports_first_and_stops_when_the_export_fails(self):
        with mock.patch.object(web, "cmd_export", return_value=1) as ran, mock.patch.object(publish, "publish") as up, mock.patch.object(publish, "probe") as asked:
            self.assertEqual(self.cli("publish")[0], 1)
            self.assertEqual((ran.call_count, up.call_count, asked.call_count), (1, 0, 0))
            ran.return_value = 0
            self.assertEqual(self.cli("publish", "--dry-run")[0], 0)
            self.assertEqual((up.call_count, asked.call_count), (1, 0))
            asked.return_value = False
            self.assertEqual(self.cli("publish")[0], 1)
            self.assertEqual(asked.call_count, 1)
            self.assertEqual(self.cli("publish", "--forget-old-keys")[0], 1)
            self.assertEqual(ran.call_count, 3)

    def test_a_new_key_is_made_before_the_export_and_not_when_something_is_missing(self):
        path = self.work / "keys" / "site.cipher"
        with mock.patch.object(web, "cmd_export", side_effect=lambda a: len(export.read_cipher(self.work)) - 2) as ran, \
                mock.patch.object(publish, "publish"), mock.patch.object(publish, "probe", return_value=True):
            self.assertEqual(self.cli("publish", "--new-key")[0], 0)
            before = path.read_bytes()
            self.sealed.unlink()
            code, said = self.cli("publish", "--new-key")
            self.assertEqual((code, path.read_bytes(), ran.call_count), (2, before, 1))
            self.assertIn("no token of Cloudflare is stored", said)
        for both in (("--new-key", "--dry-run"), ("--new-key", "--forget-old-keys")):
            with self.assertRaises(SystemExit):
                self.cli("publish", *both)

    def test_a_wrong_passphrase_exits_5_before_the_export(self):
        path = self.work / "keys" / "site.cipher"
        before = path.read_bytes()
        self.asked.return_value = PHRASE + "x"
        with mock.patch.object(web, "cmd_export") as ran:
            for more in ((), ("--new-key",), ("--forget-old-keys",)):
                code, said = self.cli("publish", *more)
                self.assertEqual((code, ran.call_count, path.read_bytes()), (5, 0, before), said)
                self.assertIn("wrong passphrase", said)

    def test_a_dry_run_asks_nothing(self):
        with mock.patch.object(web, "cmd_export", return_value=0):
            self.assertEqual(self.cli("publish", "--dry-run")[0], 0)
        self.assertEqual(self.asked.call_count, 0)

    def test_one_publish_asks_once(self):
        with mock.patch.object(web, "cmd_export", return_value=0), mock.patch.object(publish, "probe", return_value=True), \
                mock.patch.object(publish.wrangler, "__defaults__", (b"", "error", self.runner())), \
                mock.patch.object(publish.publish, "__defaults__", (False, False, None, self.runner(), self.said.append)):
            code, said = self.cli("publish")
        self.assertEqual((code, len(self.calls), self.asked.call_count), (0, 1, 1), said)

    def test_takedown_asks_for_the_passphrase_only_and_exports_nothing(self):
        for argv, database in ((("takedown",), False), (("takedown", "--database"), True)):
            with mock.patch.object(web, "cmd_export") as ran, mock.patch.object(publish, "probe") as asked, \
                    mock.patch.object(publish, "wrangler", return_value=publish.Ran(0, "", "")) as called:
                code, said = self.cli(*argv)
            self.assertEqual((code, ran.call_count, asked.call_count, called.call_count), (0, 0, 0, 1 + database), said)
            self.assertIn("taken down", said)

    def test_probe_and_gate_name_the_missing_file(self):
        (self.work / "keys" / "site.host").unlink()
        for argv in (("probe",), ("gate", "list"), ("publish",)):
            self.assertEqual(self.cli(*argv), (2, "web: WORK/keys/site.host is missing\n"))


if __name__ == "__main__":
    unittest.main()
