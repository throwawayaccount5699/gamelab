"""The tokens that publish, on a machine without a macOS keychain: one encrypted file per login.

Why: on macOS the token is in a keychain that asks the maintainer. Linux (WSL) has none that works without a desktop,
so the token is in ~/.config/gamelab-ship/LOGIN.token, encrypted with AES-256-GCM under a key that scrypt makes from a
passphrase. The passphrase is typed at the terminal for every use and kept nowhere. scripts/vault.py is the command;
`ship_token` of scripts/publish.py asks here on Linux.

The login is bound into the cipher, so a file that is renamed to another login does not open. What this does not stop: a
program of the same user can copy the file and guess at it (hence scrypt and SHORTEST), delete it, change this code, or
read the token out of the environment of the git and gh that get it.
"""
import ctypes
import os
import re
import resource
import secrets
import select
import signal
import stat
import sys
import tempfile
import termios
from contextlib import contextmanager, suppress
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"gamelab-vault-1\n"  # the format, with the numbers below: a change of them needs another one
SALT, NONCE = 16, 12  # bytes
COST = {"n": 2 ** 17, "r": 8, "p": 1}  # 128 MB for each guess
CLOUDFLARE = "cloudflare"  # the name of the hosted copy's deploy token, which is no login of GitHub
LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")  # GitHub's limit; an old token has 40 characters
SHORTEST = 16  # characters of a passphrase: whoever copies the file can try as many as their machines allow
FEWEST = 8  # different characters in it
PERSON = 300  # seconds for typing one line
STOPS = (signal.SIGINT, signal.SIGQUIT, signal.SIGTERM, signal.SIGHUP)
LARGEST = 10_000  # bytes of a file that are read: far more than a token needs


class Refused(Exception):
    """Why there is no token, or why none was stored. It never holds a token or a passphrase."""


def folder():
    return Path.home() / ".config" / "gamelab-ship"


def file_name(login):
    if not LOGIN.fullmatch(login):
        raise Refused("that is not a login of GitHub")  # not shown: it can be a token in the wrong place
    return f"{login}.token"


def cipher(passphrase, salt):
    return AESGCM(Scrypt(salt=salt, length=32, **COST).derive(passphrase.encode("utf-8")))


def seal(login, passphrase, token):
    salt, nonce = os.urandom(SALT), os.urandom(NONCE)
    return MAGIC + salt + nonce + cipher(passphrase, salt).encrypt(nonce, token.encode("utf-8"), login.encode("utf-8"))


def unseal(login, passphrase, blob):
    """The token, "" for a wrong passphrase, another login's file or a changed one: the cipher cannot tell them apart."""
    salt, nonce, body = (blob[len(MAGIC):][part] for part in
                         (slice(SALT), slice(SALT, SALT + NONCE), slice(SALT + NONCE, None)))
    if not blob.startswith(MAGIC) or not body:
        return ""
    try:
        return cipher(passphrase, salt).decrypt(nonce, body, login.encode("utf-8")).decode("utf-8")
    except InvalidTag:
        return ""


@contextmanager
def opened(path, flags, what, kind, mode, **at):
    """The descriptor of a file or a folder that is the user's own and closed to everyone else, else Refused. The checks
    ask about what was opened, so a name that changes meanwhile does not matter, and a link is not followed."""
    try:
        fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600, **at)
    except FileNotFoundError:
        raise
    except OSError as e:
        raise Refused(f"{what} is a link, or cannot be opened ({e.strerror})") from None
    try:
        s = os.fstat(fd)
        if not kind(s.st_mode):
            raise Refused(f"{what} is not a plain file")
        if s.st_uid != os.geteuid():
            raise Refused(f"{what} belongs to another user")
        if stat.S_IMODE(s.st_mode) != mode:
            raise Refused(f"{what} has mode {stat.S_IMODE(s.st_mode):04o}, not {mode:04o}")
        yield fd
    finally:
        os.close(fd)


def opened_folder():
    return opened(folder(), os.O_RDONLY | os.O_DIRECTORY, str(folder()), stat.S_ISDIR, 0o700)


def store(login, passphrase, token):
    """Write the file of `login` in one step: a run that stops leaves the old one or the new one, never a part of one."""
    name = file_name(login)
    part = f".{login}.{secrets.token_hex(8)}"
    blob = seal(login, passphrase, token)
    try:
        folder().parent.mkdir(parents=True, exist_ok=True)
        folder().mkdir(mode=0o700, exist_ok=True)
        with opened_folder() as at:
            with opened(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, "the new file", stat.S_ISREG, 0o600, dir_fd=at) as fd:
                try:  # from here on the part is ours, so ours to remove
                    if os.write(fd, blob) != len(blob):
                        raise Refused("the token was not written whole: nothing stored")
                    os.fsync(fd)
                    os.replace(part, name, src_dir_fd=at, dst_dir_fd=at)
                except BaseException:
                    with suppress(OSError):
                        os.unlink(part, dir_fd=at)
                    raise
            try:
                os.fsync(at)
            except OSError as e:
                raise Refused(f"{name} is stored, but the disk did not confirm it ({e.strerror}): after a crash the file "
                              "from before can be back. Run put again") from None
    except OSError as e:
        raise Refused(f"the token was not stored ({e.strerror})") from None


def read(login):
    """The encrypted file of `login`."""
    name = file_name(login)
    try:
        with opened_folder() as at, opened(name, os.O_RDONLY, name, stat.S_ISREG, 0o600, dir_fd=at) as fd:
            return os.read(fd, LARGEST)
    except FileNotFoundError:
        raise Refused("no token is stored for that login: scripts/vault.py put LOGIN") from None
    except OSError as e:
        raise Refused(f"{name} cannot be read ({e.strerror})") from None


def no_dumps():
    """From here on a crash of this process leaves no copy of its memory, which holds what is typed. Linux gives a dump to
    a program (as WSL does) whatever the limit says, so it is told apart; that also closes the memory and the environment
    of this process to others of the same user. A program that is started later gets the limit only."""
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.platform == "linux" and ctypes.CDLL(None).prctl(4, 0, 0, 0, 0):  # PR_SET_DUMPABLE
        raise Refused("Linux did not switch core dumps off, and one could hold the passphrase")


@contextmanager
def noted_signals():
    """A descriptor that gets a byte for each of STOPS, which do nothing else meanwhile: so none can end the process while
    the terminal hides what is typed. The first one takes effect at the end."""
    out, into = os.pipe()
    before = {}
    try:
        for number in STOPS:
            if signal.getsignal(number) != signal.SIG_IGN:  # `nohup` stays what it is
                before[number] = signal.signal(number, lambda got, _: os.write(into, bytes([got])))
        yield out
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
        came = os.read(out, 1) if select.select([out], [], [], 0)[0] else b""
        os.close(out)
        os.close(into)
        if came:
            signal.raise_signal(came[0])


def typed(prompt):
    """One line typed at the controlling terminal and not shown there. Never from stdin, which a program can fill: so not
    `getpass`, which reads stdin when there is no terminal."""
    no_dumps()
    try:
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY | os.O_CLOEXEC)
    except OSError:
        raise Refused("there is no terminal to type at: run it by hand in a terminal window") from None
    line = b""
    try:
        before = termios.tcgetattr(fd)
        hidden = [*before]
        hidden[3] = hidden[3] & ~(termios.ECHO | termios.ECHONL) | termios.ICANON | termios.ISIG
        with noted_signals() as signals:
            try:
                termios.tcsetattr(fd, termios.TCSAFLUSH, hidden)  # what was typed before the question does not count
                os.write(fd, prompt.encode("utf-8"))
                while not line.endswith(b"\n"):
                    ready = select.select([fd, signals], [], [], PERSON)[0]
                    if not ready:
                        raise Refused(f"nothing was typed for {PERSON // 60} minutes")
                    more = b"" if signals in ready else os.read(fd, 4096)
                    if not more:
                        raise Refused("stopped at the question")
                    line += more
            finally:
                termios.tcsetattr(fd, termios.TCSAFLUSH, before)
                os.write(fd, b"\n")
        return line[:-1].decode("utf-8")
    except (OSError, termios.error, UnicodeDecodeError) as e:
        raise Refused(f"the terminal gave no text ({type(e).__name__})") from None
    finally:
        os.close(fd)


@contextmanager
def environment(without, **more):
    """This process's environment without the variables that `without` is true for, and with `more`, until the end."""
    before = dict(os.environ)
    try:
        for name in filter(without, before):
            del os.environ[name]
        os.environ.update(more)
        yield
    finally:
        for name in [name for name in os.environ if name not in before]:
            del os.environ[name]
        os.environ.update(before)


@contextmanager
def own_gh():
    """For the calls of `gh` that get a token: without what the user's settings tell it, one of which (`http_unix_socket`,
    GH_HOST) is enough to send the token elsewhere. The variables of a proxy stay, because a machine may need one, and it
    sees no token: the connection through it is encrypted for GitHub. So the variables that say whom to believe that it is
    GitHub (SSL_CERT_FILE, SSL_CERT_DIR) go, and the one that writes the keys of a connection down (SSLKEYLOGFILE)."""
    with tempfile.TemporaryDirectory(prefix="gamelab-gh-") as empty, environment(
            lambda name: name.startswith(("GH_", "GITHUB_")) or name in ("SSL_CERT_FILE", "SSL_CERT_DIR", "SSLKEYLOGFILE"),
            GH_CONFIG_DIR=empty, GH_TELEMETRY="false"):  # telemetry: a user who switched it off keeps it off
        yield


def put(login):
    """Ask for a passphrase, twice, and for the token of `login`, and store it."""
    file_name(login)
    passphrase = typed(f"New passphrase, at least {SHORTEST} characters: ")
    if len(passphrase) < SHORTEST:
        raise Refused(f"the passphrase is too short: at least {SHORTEST} characters, because whoever copies the file "
                      "can guess at it")
    if not passphrase.isprintable():
        raise Refused("the passphrase may hold plain characters only: a tab or an arrow key got into it")
    if len(set(passphrase)) < FEWEST:
        raise Refused(f"the passphrase is too easy to guess: it needs {FEWEST} different characters")
    if typed("The same passphrase again: ") != passphrase:
        raise Refused("the two passphrases are not the same: nothing stored")
    token = typed("The token: ").strip()
    if not re.fullmatch(r"[!-~]{1,1000}", token):
        raise Refused("that is no token: one word of plain letters, digits and signs. Nothing stored")
    store(login, passphrase, token)


def token(login):
    """The token of `login`, for whoever types its passphrase now; "" when that is a wrong one or the file was changed."""
    blob = read(login)  # first: no one types a passphrase for a file that is not there or not to be trusted
    return unseal(login, typed(f"Passphrase for the token of {login}: "), blob)


def names():
    """The logins that have a file, in order."""
    try:
        with opened_folder() as at:
            found = [name.removesuffix(".token") for name in os.listdir(at) if name.endswith(".token")]
    except FileNotFoundError:
        return []
    except OSError as e:
        raise Refused(f"{folder()} cannot be read ({e.strerror})") from None
    return sorted(login for login in found if LOGIN.fullmatch(login))
