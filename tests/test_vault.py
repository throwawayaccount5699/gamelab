"""gamelab/vault.py and scripts/vault.py: the tokens that publish, on Linux. Every login, token and passphrase is made up,
every store is in a temporary folder, and `gh` is a stand-in on PATH: nothing here reaches GitHub or a real token."""
import os
import pty
import select
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from gamelab import vault
from tests.test_publish import OWNER as LOGIN
from tests.test_publish import TOKEN, Base

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "vault.py"
OTHER = "Made-Up-Other"
PHRASE = "made up words for a test"


def opened(login, passphrase):
    """What the store gives to someone who types this passphrase."""
    with mock.patch.object(vault, "typed", return_value=passphrase):
        return vault.token(login)


class Home(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        patch = mock.patch.dict(os.environ, HOME=str(self.tmp))
        patch.start()
        self.addCleanup(patch.stop)
        self.folder = self.tmp / ".config" / "gamelab-ship"
        self.file = self.folder / f"{LOGIN}.token"


class Store(Home):
    def setUp(self):
        super().setUp()
        vault.store(LOGIN, PHRASE, TOKEN)

    def test_the_right_passphrase_gives_the_token_and_a_wrong_one_nothing(self):
        self.assertEqual(opened(LOGIN, PHRASE), TOKEN)
        self.assertEqual(opened(LOGIN, PHRASE + "x"), "")
        self.assertNotIn(TOKEN.encode(), self.file.read_bytes())

    def test_a_file_renamed_to_another_login_does_not_open(self):
        self.file.rename(self.folder / f"{OTHER}.token")
        self.assertEqual(opened(OTHER, PHRASE), "")

    def test_one_changed_byte_in_any_part_gives_nothing(self):
        whole = self.file.read_bytes()
        for at in (0, len(vault.MAGIC), len(vault.MAGIC) + 16, len(vault.MAGIC) + 28, len(whole) - 1):
            with self.subTest(at=at):
                self.file.write_bytes(whole[:at] + bytes([whole[at] ^ 1]) + whole[at + 1:])
                self.assertEqual(opened(LOGIN, PHRASE), "")
        self.file.write_bytes(whole[:20])
        self.assertEqual(opened(LOGIN, PHRASE), "")

    def refused(self, says):
        with self.assertRaisesRegex(vault.Refused, says):
            opened(LOGIN, PHRASE)

    def test_only_the_owner_may_have_any_right_to_the_file_and_the_folder(self):
        self.assertEqual((self.file.stat().st_mode & 0o777, self.folder.stat().st_mode & 0o777), (0o600, 0o700))
        for path, mode, right in ((self.file, 0o640, 0o600), (self.file, 0o604, 0o600), (self.folder, 0o750, 0o700)):
            with self.subTest(path=path.name, mode=oct(mode)):
                path.chmod(mode)
                self.refused(f"mode {mode:04o}, not {right:04o}")
                path.chmod(right)

    def test_a_file_or_a_folder_of_another_owner_is_refused(self):
        me = os.geteuid()
        for what, asked in (("gamelab-ship", [me + 1]), (LOGIN, [me, me + 1])):  # the folder is looked at first
            with self.subTest(what=what), mock.patch.object(vault.os, "geteuid", side_effect=asked):
                self.refused(f"{what}.* another user")

    def test_a_link_is_refused_even_to_a_good_file(self):
        kept = self.file.rename(self.folder / "kept")
        self.file.symlink_to(kept)
        self.refused("link")
        self.file.unlink()
        kept.rename(self.file)
        real = self.folder.rename(self.tmp / "real")
        self.folder.symlink_to(real)
        self.refused("link")

    def test_what_is_no_file_is_refused_without_waiting(self):
        self.file.unlink()
        self.refused("no token is stored")
        os.mkfifo(self.file, 0o600)
        self.refused("not a plain file")

    def test_a_write_that_fails_leaves_the_old_file_and_nothing_else(self):
        for name in ("fsync", "replace"):
            with self.subTest(name=name), mock.patch.object(vault.os, name, side_effect=OSError(28, "disk full")):
                with self.assertRaisesRegex(vault.Refused, "disk full"):
                    vault.store(LOGIN, PHRASE, "another-token")
            self.assertEqual([f.name for f in self.folder.iterdir()], [self.file.name])
            self.assertEqual(opened(LOGIN, PHRASE), TOKEN)
        vault.store(LOGIN, PHRASE, "another-token")
        self.assertEqual(opened(LOGIN, PHRASE), "another-token")

    def test_nothing_is_written_to_a_folder_that_others_can_open(self):
        self.folder.chmod(0o755)
        with self.assertRaisesRegex(vault.Refused, "mode 0755"):
            vault.store(OTHER, PHRASE, TOKEN)
        self.assertEqual([f.name for f in self.folder.iterdir()], [self.file.name])

    def test_a_login_that_is_a_path_is_refused(self):
        for login in ("../x", "a/b", "", ".x", "-x", "a\n"):
            with self.subTest(login=login), self.assertRaisesRegex(vault.Refused, "not a login"):
                vault.store(login, PHRASE, TOKEN)

    def test_the_names(self):
        vault.store(OTHER, PHRASE, TOKEN)
        for name in (".Made-Up-Owner.123", ".token", "a b.token", "\x1b[2K.token", "a.txt"):
            (self.folder / name).touch()
        self.assertEqual(vault.names(), [OTHER, LOGIN])

    def test_the_format_and_what_a_guess_costs(self):
        blob = self.file.read_bytes()  # opened here without the code under test: the file must not get cheaper to guess at
        self.assertEqual(blob[:16], b"gamelab-vault-1\n")
        key = Scrypt(salt=blob[16:32], length=32, n=131072, r=8, p=1).derive(PHRASE.encode())
        self.assertEqual(AESGCM(key).decrypt(blob[32:44], blob[44:], LOGIN.encode()), TOKEN.encode())

    def test_salt_and_nonce_are_new_each_time(self):
        first = self.file.read_bytes()
        vault.store(LOGIN, PHRASE, TOKEN)
        second = self.file.read_bytes()
        self.assertNotEqual(first[16:32], second[16:32])
        self.assertNotEqual(first[32:44], second[32:44])

    def test_a_planted_file_is_neither_filled_nor_removed(self):
        with mock.patch.object(vault.secrets, "token_hex", return_value="known"):
            planted = self.folder / f".{LOGIN}.known"
            planted.write_text("planted", encoding="utf-8")
            planted.chmod(0o600)
            with self.assertRaises(vault.Refused):
                vault.store(LOGIN, PHRASE, "another-token")
        self.assertEqual(planted.read_text(encoding="utf-8"), "planted")
        self.assertEqual(opened(LOGIN, PHRASE), TOKEN)

    def test_a_short_write_is_no_file(self):
        write = os.write
        with mock.patch.object(vault.os, "write", lambda fd, data: write(fd, data[:-1])), \
                self.assertRaisesRegex(vault.Refused, "not written whole"):
            vault.store(LOGIN, PHRASE, "another-token")
        self.assertEqual([f.name for f in self.folder.iterdir()], [self.file.name])
        self.assertEqual(opened(LOGIN, PHRASE), TOKEN)

    def test_the_folder_goes_to_the_disk_after_the_new_name(self):
        seen, fsync, before = [], os.fsync, self.file.stat().st_ino

        def look(fd):
            seen.append((stat.S_ISDIR(os.fstat(fd).st_mode), self.file.stat().st_ino != before))
            fsync(fd)
        with mock.patch.object(vault.os, "fsync", look):
            vault.store(LOGIN, PHRASE, TOKEN)
        self.assertEqual(seen, [(False, False), (True, True)])

    def test_a_folder_that_the_disk_does_not_confirm_is_said_as_it_is(self):
        with mock.patch.object(vault.os, "fsync", side_effect=[None, OSError(5, "made-up trouble")]), \
                self.assertRaises(vault.Refused) as e:
            vault.store(LOGIN, PHRASE, "another-token")
        self.assertIn("is stored, but", str(e.exception))
        self.assertIn("made-up trouble", str(e.exception))
        self.assertEqual(opened(LOGIN, PHRASE), "another-token")

    def test_a_disk_that_fails_while_reading_is_refused(self):
        for name, ask in (("read", lambda: vault.read(LOGIN)), ("fstat", lambda: vault.read(LOGIN)),
                          ("listdir", vault.names)):
            with self.subTest(name=name), mock.patch.object(vault.os, name, side_effect=OSError(5, "made-up trouble")), \
                    self.assertRaisesRegex(vault.Refused, "made-up trouble"):
                ask()


class NoStore(Home):
    def test_no_folder_is_no_token(self):
        self.assertEqual(vault.names(), [])
        with self.assertRaisesRegex(vault.Refused, "no token is stored"):
            opened(LOGIN, PHRASE)


GH = f"""#!{sys.executable} -I
import os, sys
if sys.argv[1:] != ["api", "--hostname", "github.com", "user", "--jq", ".login"]:
    sys.exit("HTTP 500")
if os.environ["GH_TOKEN"] != "{TOKEN}":
    sys.exit("bad token " + os.environ["GH_TOKEN"])
names = [name for name in os.environ if name.startswith(("GH_", "GITHUB_", "SSL"))]
if sorted(names) != ["GH_CONFIG_DIR", "GH_TELEMETRY", "GH_TOKEN"] or os.listdir(os.environ["GH_CONFIG_DIR"]):
    sys.exit("gh follows settings of the user")
print(os.environ["WHOSE"])
"""


# Runs a command as a shell does, and then says how it ended and whether the terminal shows again what is typed. What the
# keyboard sends reaches both; SIGTERM and SIGHUP are passed on.
SHELL = """
import os, signal, subprocess, sys, termios
for number in (signal.SIGINT, signal.SIGQUIT):
    signal.signal(number, lambda *_: None)
for number in (signal.SIGTERM, signal.SIGHUP):
    signal.signal(number, lambda number, _: os.kill(child.pid, number))
child = subprocess.Popen(sys.argv[1:])
child.wait()
flags = termios.tcgetattr(os.open("/dev/tty", os.O_RDWR))[3]
print("ended", child.returncode, "echo", bool(flags & termios.ECHO))
"""


def at_terminal(command, *answers, ahead=b""):
    """(exit code, all that the terminal showed) of `command` with a terminal of its own, where each answer is typed once
    a question stands there: a text and Enter, bytes as they are, or a signal. `ahead` is typed before any question. Its
    stdin is no terminal, so an answer that is taken from there would be missing."""
    pid, fd = pty.fork()
    if not pid:
        try:
            for number in (signal.SIGINT, signal.SIGQUIT, signal.SIGTERM, signal.SIGHUP):
                signal.signal(number, signal.SIG_DFL)  # a test in the background of a shell inherits an ignored Ctrl-C
            os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
            os.execv(command[0], command)
        finally:
            os._exit(99)
    if ahead:
        os.write(fd, ahead)
    shown, asked, left = b"", 0, list(answers)
    while select.select([fd], [], [], 60)[0]:
        try:
            more = os.read(fd, 4096)
        except OSError:  # Linux: the other side is closed
            break
        if not more:
            break
        shown += more
        if left and shown[asked:].endswith(b": "):
            asked = len(shown)
            answer = left.pop(0)
            if isinstance(answer, signal.Signals):
                os.kill(pid, answer)
            else:
                os.write(fd, answer if isinstance(answer, bytes) else answer.encode() + b"\n")
    os.close(fd)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), shown.decode()


class Command(Home):
    def setUp(self):
        super().setUp()
        gh = self.tmp / "bin" / "gh"
        gh.parent.mkdir()
        gh.write_text(GH, encoding="utf-8")
        gh.chmod(0o755)
        os.environ.update(PATH=f"{gh.parent}{os.pathsep}{os.environ['PATH']}", WHOSE=LOGIN)

    def vault(self, *argv, typed=(), ahead=b"", shell=False):
        """(exit code, what it showed), with no token and no passphrase in it."""
        around = [sys.executable, "-c", SHELL] if shell else []
        code, out = at_terminal([*around, sys.executable, str(SCRIPT), *argv], *typed, ahead=ahead)
        for secret in (TOKEN, *(text for text in typed if text and isinstance(text, str))):
            self.assertNotIn(secret, out)
        self.assertNotIn("Traceback", out)
        return code, out

    def test_put_asks_twice_and_stores(self):
        code, out = self.vault("put", LOGIN, typed=(PHRASE, PHRASE, TOKEN))
        self.assertEqual(code, 0, out)
        self.assertEqual(opened(LOGIN, PHRASE), TOKEN)

    def test_put_stores_cloudflare_under_the_name_that_the_deploy_reads(self):
        code, out = self.vault("put", "Cloudflare", typed=(PHRASE, PHRASE, TOKEN))
        self.assertEqual(code, 0, out)
        self.assertEqual(vault.names(), ["cloudflare"])
        self.assertEqual(opened("cloudflare", PHRASE), TOKEN)
        self.assertEqual(self.vault("run", "CloudFlare", "--env", "A", "--", "true", typed=(PHRASE,))[0], 0)

    def test_put_refuses_what_it_should_not_keep(self):
        short = PHRASE[:vault.SHORTEST - 1]
        for typed, says in (((short, short, TOKEN), f"{vault.SHORTEST} characters"),
                            ((PHRASE, PHRASE + "x", TOKEN), "not the same"),
                            ((PHRASE + "\t", PHRASE + "\t", TOKEN), "plain characters"), ((PHRASE, PHRASE, ""), "no token"),
                            ((PHRASE, PHRASE, "two words"), "no token")):
            with self.subTest(says=says):
                code, out = self.vault("put", LOGIN, typed=typed)
                self.assertEqual(code, 5, out)
                self.assertIn(says, out)
                self.assertFalse(self.file.exists())

    def test_the_help_says_the_limit(self):
        p = subprocess.run([sys.executable, str(SCRIPT), "put", "--help"], capture_output=True, text=True)
        self.assertIn(f"{vault.SHORTEST} characters", " ".join(p.stdout.split()))

    def test_check_says_whose_the_token_is(self):
        vault.store(LOGIN, PHRASE, TOKEN)
        self.assertEqual(self.vault("check", LOGIN, typed=(PHRASE,))[0], 0)
        code, out = self.vault("check", LOGIN, typed=(PHRASE + "x",))
        self.assertEqual(code, 5, out)
        self.assertIn("wrong passphrase", out)
        os.environ["WHOSE"] = OTHER
        code, out = self.vault("check", LOGIN, typed=(PHRASE,))
        self.assertEqual(code, 1, out)
        vault.store(LOGIN, PHRASE, "revoked-token")
        code, out = self.vault("check", LOGIN, typed=(PHRASE,))
        self.assertEqual(code, 5, out)
        self.assertNotIn("revoked-token", out)

    def test_check_asks_github_itself_whatever_gh_is_told(self):
        vault.store(LOGIN, PHRASE, TOKEN)
        settings = self.tmp / "settings"
        settings.mkdir()
        (settings / "config.yml").write_text("http_unix_socket: /made/up\n", encoding="utf-8")
        with mock.patch.dict(os.environ, GH_HOST="example.com", GH_CONFIG_DIR=str(settings), GITHUB_TOKEN="made-up",
                             SSL_CERT_FILE="made-up", SSL_CERT_DIR="made-up", SSLKEYLOGFILE="made-up",
                             GH_ENTERPRISE_TOKEN="made-up", GH_DEBUG="api"):  # the stand-in fails when it sees any
            code, out = self.vault("check", LOGIN, typed=(PHRASE,))
        self.assertEqual(code, 0, out)

    def test_check_never_shows_the_token_of_cloudflare_to_github(self):
        started = self.tmp / "started"
        (self.tmp / "bin" / "gh").write_text(f"#!/bin/sh\ntouch '{started}'\n", encoding="utf-8")
        vault.store("cloudflare", PHRASE, TOKEN)
        for name in ("cloudflare", "Cloudflare"):
            code, out = self.vault("check", name, typed=(PHRASE,))
            self.assertEqual(code, 2, out)
            self.assertNotIn("Passphrase", out)
        self.assertFalse(started.exists())

    def test_check_takes_a_login_in_any_case(self):
        vault.store(LOGIN, PHRASE, TOKEN)
        os.environ["WHOSE"] = LOGIN.upper()
        code, out = self.vault("check", LOGIN, typed=(PHRASE,))
        self.assertEqual(code, 0, out)

    def test_what_was_typed_before_the_question_is_no_answer(self):
        vault.store(LOGIN, PHRASE, TOKEN)
        code, out = self.vault("check", LOGIN, typed=(PHRASE,), ahead=b"typed ahead\n")
        self.assertEqual(code, 0, out)

    def test_the_terminal_shows_again_what_is_typed_however_it_ends(self):
        vault.store(LOGIN, PHRASE, TOKEN)
        for answer, ended in ((PHRASE, 0), (b"\x03", 5), (b"\x04", 5), (b"\x1c", -signal.SIGQUIT),
                              (signal.SIGTERM, -signal.SIGTERM), (signal.SIGHUP, -signal.SIGHUP)):
            with self.subTest(answer="the passphrase" if answer == PHRASE else answer):
                out = self.vault("check", LOGIN, typed=(answer,), shell=True)[1]
                self.assertIn(f"ended {int(ended)} echo True", out)
                if answer == b"\x03":
                    self.assertIn("stopped", out)

    def test_no_core_dump(self):
        vault.store(LOGIN, PHRASE, TOKEN)
        got = self.tmp / "got"
        code, out = self.vault("run", LOGIN, "--env", "A", "--", "sh", "-c", 'ulimit -Hc > "$0"', str(got), typed=(PHRASE,))
        self.assertEqual((code, got.read_text(encoding="utf-8")), (0, "0\n"), out)

    def test_linux_is_told_too_because_a_dump_to_a_program_ignores_the_limit(self):
        with mock.patch.object(vault.sys, "platform", "linux"), mock.patch.object(vault.resource, "setrlimit"), \
                mock.patch.object(vault.ctypes, "CDLL") as libc:
            libc.return_value.prctl.return_value = 0
            vault.no_dumps()
            libc.return_value.prctl.assert_called_once_with(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE, linux/prctl.h
            libc.return_value.prctl.return_value = -1
            with self.assertRaises(vault.Refused):
                vault.no_dumps()

    @unittest.skipUnless(sys.platform == "linux", "only Linux has it")
    def test_linux_keeps_no_dump_of_it(self):
        code = "import ctypes; from gamelab import vault; vault.no_dumps(); print(ctypes.CDLL(None).prctl(3, 0, 0, 0, 0))"
        p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=SCRIPT.parent.parent)
        self.assertEqual(p.stdout, "0\n", p.stderr)

    def test_a_token_given_as_an_argument_is_not_printed(self):
        vault.store(LOGIN, PHRASE, TOKEN)
        for given in ("ghp_" + "Made1Up2" * 4, "github_pat_" + "Made1Up2" * 4, "0a1b2c3d" * 5, "made-up-token-of-another"):
            for argv in ((given,), ("put", given), ("check", given), ("put", LOGIN, given), ("list", given),
                         ("check", LOGIN, "--token", given), ("check", LOGIN, f"--token={given}"),
                         ("run", given, "--env", "A", "--", "true"), ("run", LOGIN, "--env", given + "=", "--", "true")):
                with self.subTest(argv=argv):
                    code, out = self.vault(*argv, typed=(b"\x03",))
                    self.assertIn(code, (2, 5), out)
                    self.assertNotIn(given, out)
            if "_" in given:  # one that GitHub gives out: its form is known
                for argv in (("--env", given, "--", "true"), ("--env", "A", "--", "echo", f"token={given}")):
                    code, out = self.vault("run", LOGIN, *argv)
                    self.assertEqual(code, 2, out)
                    self.assertNotIn(given, out)

    def test_a_passphrase_of_few_characters_over_and_over_is_refused(self):
        for phrase, code in (("abcdefg" * 3, 5), ("abcdefgh" * 2, 0)):
            got, out = self.vault("put", OTHER, typed=(phrase, phrase, TOKEN))
            self.assertEqual(got, code, out)
            if code:
                self.assertIn("8 different", out)

    def test_the_help_of_run_says_what_it_does_not_guard(self):
        p = subprocess.run([sys.executable, str(SCRIPT), "run", "--help"], capture_output=True, text=True)
        text = " ".join(p.stdout.split())
        for says in ("follows the user's own settings", "scripts/publish.py or scripts/ship.py"):
            self.assertIn(says, text)

    def test_list_shows_the_names(self):
        vault.store(LOGIN, PHRASE, TOKEN)
        self.assertEqual(self.vault("list"), (0, LOGIN + "\r\n"))

    def test_run_gives_the_token_to_one_command(self):
        vault.store(LOGIN, PHRASE, TOKEN)
        got = self.tmp / "got"
        program = 'printf "%s|%s" "$MADE_UP" "$*" > "$0"; exit 7'
        code, out = self.vault("run", LOGIN, "--env", "MADE_UP", "--", "sh", "-c", program, str(got), "-a", "--", "b",
                               typed=(PHRASE,))
        self.assertEqual(code, 7, out)
        self.assertEqual(got.read_text(encoding="utf-8"), f"{TOKEN}|-a -- b")
        self.assertLess(out.index("MADE_UP"), out.index("Passphrase"))  # what gets the token is shown before the question

    def test_run_keeps_every_later_pair_of_dashes(self):
        vault.store(LOGIN, PHRASE, TOKEN)
        prog, got = self.tmp / "bin" / "made-up-prog", self.tmp / "got"
        prog.write_text(f'#!/bin/sh\nprintf "%s|" "$0" "$@" > "{got}"\n', encoding="utf-8")
        prog.chmod(0o755)
        code, out = self.vault("run", LOGIN, "--env", "A", "--", "made-up-prog", "--", "--", "a", typed=(PHRASE,))
        self.assertEqual((code, got.read_text(encoding="utf-8")), (0, f"{prog}|--|--|a|"), out)
        self.assertIn(str(prog), out)  # the program itself, not only the name that was given
        code, out = self.vault("run", LOGIN, "--env", "A", "made-up-prog", "--", "a")
        self.assertEqual(code, 2, out)  # the first pair ends the options of `run`, so none of the command's may stand for it

    def test_run_names_the_program_from_the_root_and_a_link_with_what_it_leads_to(self):
        vault.store(LOGIN, PHRASE, TOKEN)
        real = self.tmp / "real-prog"
        real.write_text("#!/bin/sh\n", encoding="utf-8")
        real.chmod(0o755)
        link = self.tmp / "bin" / "made-up-link"
        link.symlink_to(real)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)
        for given in ("made-up-link", "bin/made-up-link"):
            code, out = self.vault("run", LOGIN, "--env", "A", "--", given, typed=(PHRASE,))
            self.assertEqual(code, 0, out)
            shown = out.replace("\r\n", "").partition("Passphrase")[0]
            self.assertIn(str(link), shown)
            self.assertIn(str(real), shown)

    def test_run_refuses_before_it_asks(self):
        vault.store(LOGIN, PHRASE, TOKEN)
        for says, *argv in (("name of a variable", "--env", "A=B", "--", "true"), ("after `--`", "--env", "A", "--"),
                           ("no such command", "--env", "A", "--", "no-such-made-up-command")):
            with self.subTest(argv=argv):
                code, out = self.vault("run", LOGIN, *argv)
                self.assertEqual(code, 2, out)
                self.assertIn(says, out)
                self.assertNotIn("Passphrase", out)

    def test_without_a_terminal_there_is_nothing_even_with_the_passphrase_on_stdin(self):
        vault.store(LOGIN, PHRASE, TOKEN)
        code = f"from gamelab import vault; print('got', vault.token({LOGIN!r}))"
        p = subprocess.run([sys.executable, "-c", code], input=f"{PHRASE}\n" * 3, capture_output=True, text=True,
                           cwd=SCRIPT.parent.parent, start_new_session=True)
        self.assertNotIn("got", p.stdout)
        self.assertIn("no terminal", p.stderr)
        for argv in (("check", LOGIN), ("put", OTHER)):
            p = subprocess.run([sys.executable, str(SCRIPT), *argv], input=f"{PHRASE}\n{PHRASE}\n{TOKEN}\n",
                               capture_output=True, text=True, start_new_session=True)
            self.assertEqual((p.returncode, p.stdout), (5, ""), p.stderr)
            self.assertIn("no terminal", p.stderr)
        self.assertEqual(vault.names(), [LOGIN])


class Publish(Base):
    """The door of scripts/publish.py on Linux, in the made-up world of test_publish.py."""

    def comment(self, *typed):
        text = self.tmp / "comment"
        text.write_text("A clean text.\n", encoding="utf-8")
        code = (f"import sys; sys.path[:0] = {[str(SCRIPT.parent), str(SCRIPT.parent.parent)]!r}\n"
                "import pathlib, publish\n"
                f"publish.PLATFORM, publish.github.ROOT = 'linux', pathlib.Path({str(self.repo)!r})\n"
                f"sys.exit(publish.main(['comment', '7', {str(text)!r}]))")
        self.log.write_text("", encoding="utf-8")
        code, out = at_terminal([sys.executable, "-c", code], *typed)
        self.assertNotIn(TOKEN, out)
        self.assertNotIn("Traceback", out)
        lines = self.log.read_text(encoding="utf-8").splitlines()
        self.assertFalse([line for line in lines if line.startswith("security")])
        return code, out, [line for line in lines if line.startswith("gh pr")]

    def test_the_passphrase_opens_the_door(self):
        vault.store(LOGIN, PHRASE, TOKEN)
        code, out, sent = self.comment(PHRASE)
        self.assertEqual((code, len(sent)), (0, 1), out)

    def test_a_wrong_passphrase_or_no_file_stops_with_5(self):
        code, out, sent = self.comment()
        self.assertEqual((code, sent), (5, []), out)
        self.assertIn("no token is stored", out)
        vault.store(LOGIN, PHRASE, TOKEN)
        code, out, sent = self.comment(PHRASE + "x")
        self.assertEqual((code, sent), (5, []), out)
        self.assertIn("wrong passphrase", out)

    def test_ctrl_c_at_the_passphrase_says_that_nothing_was_sent(self):
        vault.store(LOGIN, PHRASE, TOKEN)
        code, out, sent = self.comment(b"\x03")
        self.assertEqual((code, sent), (130, []), out)
        self.assertEqual(out.split(": ", 1)[1].split(), "stopped: nothing sent".split())

    def test_linux_is_the_platform_of_the_store(self):
        code = (f"import sys; sys.path.insert(0, {str(SCRIPT.parent)!r}); sys.platform = 'linux'\n"
                "import publish; print(publish.PLATFORM)")
        p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        self.assertEqual(p.stdout, "linux\n", p.stderr)


if __name__ == "__main__":
    unittest.main()
