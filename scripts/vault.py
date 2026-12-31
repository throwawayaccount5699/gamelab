"""The tokens that publish, on Linux (WSL): store one under a passphrase, check it, or give it to one command.

The maintainer runs this in a terminal. On macOS the tokens are in a keychain instead (docs/design.md, "External tools").
scripts/publish.py and scripts/ship.py ask for the passphrase themselves; gamelab/vault.py says how a token is kept.

    .venv/bin/python scripts/vault.py put LOGIN                      # store or replace the token of LOGIN
    .venv/bin/python scripts/vault.py check LOGIN                    # ask GitHub whether it is the token of LOGIN
    .venv/bin/python scripts/vault.py put cloudflare                 # the token that `tools.web publish` and takedown use
    .venv/bin/python scripts/vault.py list                           # the logins that have one
    .venv/bin/python scripts/vault.py run LOGIN --env VAR -- CMD...  # CMD with the token in the variable VAR

Passphrase and token are typed or pasted at the terminal and not shown; stdin, arguments and the environment are not
read for them. Nothing here prints a token, but a CMD can: `run` shows the program and the command before it asks for
the passphrase, so read them first. It starts that very path, without core dumps. The CMD follows the user's own settings
(of git, gh and all else), which can lead the token elsewhere: to publish, use scripts/publish.py or scripts/ship.py, which
do not follow them.

Exit codes: 0 done; 1 the token is another login's; 2 bad use; 5 no token: nothing stored (or not surely: the message
says which), stopped, no terminal, a wrong passphrase, a file that is not the user's alone, or gh failed. `run` leaves
with the code of CMD.
"""
import argparse
import os
import re
import shlex
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publisher  # noqa: E402  (it puts the repository on the path)
from gamelab import vault  # noqa: E402
from notes import clean_env  # noqa: E402

TOKEN = re.compile(r"gh[a-z]_[A-Za-z0-9]{8}|github_pat_")  # how the tokens of GitHub start


class Parser(argparse.ArgumentParser):
    def error(self, message):
        """Bad use, without the words of argparse: they repeat the argument, which can be a token in the wrong place."""
        self.stop("wrong arguments")

    def stop(self, why):
        super().error(f"{why} (--help shows them)")


def token(login):
    found = vault.token(login)
    if not found:
        raise vault.Refused(f"wrong passphrase, or {login}.token was changed or belongs to another login")
    return found


def put(a):
    vault.put(a.login)
    then = "" if a.login == vault.CLOUDFLARE else f" Now: scripts/vault.py check {a.login}"
    print(f"stored: the token of {a.login}.{then}")
    return 0


def check(a):
    if a.login == vault.CLOUDFLARE:
        a.parser.stop("that is the token of Cloudflare, which GitHub must not see")
    found = token(a.login)
    with vault.own_gh():  # ask() shows nothing of what gh says
        whose = publisher.ask(["gh", "api", "--hostname", "github.com", "user", "--jq", ".login"],
                              {**clean_env(), "GH_TOKEN": found}).strip()
    if not whose:
        raise vault.Refused("GitHub did not say whose token it is: it is not valid, or gh is missing or has no network")
    if whose.casefold() != a.login.casefold():
        print(f"the token stored for {a.login} is another login's", file=sys.stderr)
        return 1
    print(f"ok: GitHub knows it as the token of {a.login}")
    return 0


def names(a):
    for login in vault.names():
        print(login)
    return 0


def run(a):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", a.env):
        a.parser.stop("--env wants the name of a variable")
    if not a.command:
        a.parser.stop("the command is missing: it goes after `--`")
    program = shutil.which(a.command[0])
    if not program:
        a.parser.stop("no such command")
    program = os.path.join(os.getcwd(), program)  # a relative one, as `which` can find it, becomes a whole path
    real = os.path.realpath(program)
    link = "" if real == program else f", which is {ascii(real)}"
    print(f"the token goes to {ascii(program)}{link}\nin {a.env}, for: {ascii(shlex.join(a.command))}", file=sys.stderr,
          flush=True)
    env = {**os.environ, a.env: token(a.login)}
    try:
        os.execve(program, a.command, env)
    except OSError as e:
        raise vault.Refused(f"the command did not start ({e.strerror})") from None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    ap = Parser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="verb", required=True)
    for name, do, text in (
            ("put", put, f"store the token of a login. The passphrase needs at least {vault.SHORTEST} characters, "
                         f"{vault.FEWEST} of them different: whoever copies the file can guess at it without end, so take "
                         "five or more random words"),
            ("check", check, "ask GitHub whose token it is; prints no token"),
            ("list", names, "the logins that have a token here"),
            ("run", run, "give the token to one command, in one variable of its environment. The command follows the "
                         "user's own settings, which can lead the token elsewhere: to publish, use scripts/publish.py or "
                         "scripts/ship.py")):
        p = sub.add_parser(name, help=text.split(".")[0], description=text)
        p.set_defaults(do=do, parser=p)
        if name != "list":
            p.add_argument("login", metavar="LOGIN")
        if name == "run":
            p.usage = "%(prog)s LOGIN --env VAR -- CMD..."
            p.add_argument("--env", metavar="VAR", required=True)
    command = []
    if argv[:1] == ["run"] and "--" in argv:  # here, because argparse takes a later `--` out of the command
        at = argv.index("--")
        argv, command = argv[:at], argv[at + 1:]
    if any(map(TOKEN.search, (*argv, *command))):
        ap.stop("an argument looks like a token: other programs can see arguments, and the shell keeps them, so revoke it")
    a = ap.parse_args(argv)
    a.command = command
    if a.verb != "list" and a.login.casefold() == vault.CLOUDFLARE:
        a.login = vault.CLOUDFLARE  # the deploy looks for this very name
    try:
        return a.do(a)
    except vault.Refused as e:
        print(e, file=sys.stderr)
        return 5
    except KeyboardInterrupt:
        print("stopped", file=sys.stderr)
        return 5


if __name__ == "__main__":
    sys.exit(main())
