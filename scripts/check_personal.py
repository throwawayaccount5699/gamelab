"""Fail when a file or a text holds personal information: names, logins, addresses, home paths, machine names.

    python3 -I scripts/check_personal.py                  # every file `git ls-files` lists: content and path
    python3 -I scripts/check_personal.py --staged         # what is staged for commit
    python3 -I scripts/check_personal.py PATH...          # only these files
    python3 -I scripts/check_personal.py --text FILE      # one text (`-`: standard input)
    python3 -I scripts/check_personal.py --message FILE   # a commit message, every line: `git commit -m` keeps a line
                                                          # that starts with #
    python3 -I scripts/check_personal.py --identity       # the name, mail and time zone the next commit would carry
    python3 -I scripts/check_personal.py --commits REV... # the commits `git rev-list REV...` lists (`A --not B` works)
    python3 -I scripts/check_personal.py --all-refs       # every commit of every ref, and the ref names
    python3 -I scripts/check_personal.py --push NAME URL  # git's pre-push protocol: ref lines on standard input
    python3 -I scripts/check_personal.py --ci             # tracked files and the commits of the GitHub event
    python3 -I scripts/check_personal.py --github         # the repository's texts on GitHub: issues, pull requests,
                                                          # comments, branch and tag names, description
    python3 -I scripts/check_personal.py --selftest       # plant every pattern in a text and detect it
    python3 -I scripts/check_personal.py --seed           # collect this machine's strings into the local list;
                                                          # --seed-from FILE (`-`: standard input) adds more lines
    python3 -I scripts/check_personal.py --allow-value PATH:LINE --reason TEXT
                                                          # an account number on this line is there by chance
    --values FILE                                         # with any mode: the accounts' own numbers (below)
    --require-local                                       # with any mode: exit 3 when there is no usable local list
                                                          # or no values file, or no number in the reply values
    --seed --shrink                                       # the list was made smaller on purpose (below)
    --notes DIR                                           # the folder of the notes files (below)
    --require-notes                                       # exit 3 when there is no such folder, or no line in it
On a machine that holds account data (keys/accounts.json or a keys/*.uid in the work folder) both hold without the
options, in every mode but --ci, --seed, --selftest and --allow-value, and the two files of numbers must be newer than the
newest capture or session folder: a check that has nothing to compare with must not pass there. The local list must hold
9 of 10 of the entries it had, and what the newest account-seeds.txt gave it: --seed writes both down beside the list
(`.seen`: a count and a time), and `--seed --shrink` accepts a list that was made smaller on purpose. When
GAMELAB_WORK_DIR names a folder without account data and the default work folder holds some, the check refuses too, so
that a variable left over from another command cannot blind it. Anyone else's machine has no such file and is checked
with what it has. (Tests plant made-up folders on such a machine: tests/conftest.py says so with a variable that counts
only with the exact sentence of TEST_SENTENCE, and only for a folder that GAMELAB_WORK_DIR names.)

Why (ENV-7): the repository is published, and a published string cannot be taken back, and scripts/check_no_game_data.py
looks for game data only. It stays the authority for that; this script has other sources of patterns and other exit
codes.

Patterns:
  g1..g10  generic ones, in GENERIC below: they name no one, so they are committed, and CI runs them. g9, a date
           with a time of day or a time with a zone, reads only Markdown files, messages and texts: who holds the
           game's logs finds an account by the minute it logged in, and code and tests hold made-up stamps. g10 finds
           the path of a notes file (NOTES_PATHS), as a file's own path or named in a text: the notes live in the
           notes folder, and a text names them as `NOTES/docs/...`. In a text it finds the paths written out there,
           a lead's and a dated name, not every path under the other folders, and no dated name in the work folder or on
           another site.
  L<n>     line n of the local list, which is never committed (nor a hash of it: a short name is guessed from its
           hash). It is $GAMELAB_PERSONAL_LIST, else keys/personal.list in the work folder. One entry per line:
             text         matched in any case: anywhere when it has 6 or more characters, as a whole word at 4 or 5
             word:text    as a whole word, whatever its length (4 or more)
             re:regex     a regular expression, in any case
             allow:text   lets an exact string stand in identity fields only; it changes nothing in files and texts
             # comment
Exceptions need an entry with a reason in ALLOWED below.

The accounts' own numbers are no patterns: what identifies an account is one long exact number, or several of its
numbers together. They are read from --values, else $GAMELAB_ACCOUNT_VALUES, else keys/account-values.txt in the work
folder (`python -m tools.accounts seeds` writes it): one login per line, numbers separated by spaces. Without the
default file this part is skipped. The same command writes a second file, $GAMELAB_REPLY_VALUES, else
keys/reply-values.txt: every long number of every server reply, one per line, whatever its field. It is compared by the
first rule only. Two rules, on content only, not on paths:
  account value    a number of 5 or more digits, 4 or more of them before its trailing zeros
  account values   two or more different numbers of one login on one line, each of 3 or more digits and not round
                   (one digit and zeros, as 200 or 5000)
A number is read whole: `1,234` and `1_234` are 1234, `734,612` too is one number, and digits inside a word, a decimal
or a version are none.
A line that holds such a number by chance (a colour, a range of source lines) is allowed with --allow-value. The entry,
a digest of the path and the line's text with the reason, goes to a local file beside the values file, with the same
name and the ending `.allow`: a pair in ALLOWED would tell everyone which file holds a number of the account. It holds
for that text in that file, wherever it stands there; an edited line, or the same line in another file, is a hit again.
Of that file only the number of lines it allowed is printed. --ci does not read it, and a text without a path has no
allowance.

The notes files hold results and stay out of this repository, but a line of them can be copied into it. The notes
folder is --notes, else $GAMELAB_NOTES_DIR, else the notes folder beside the main checkout; never a folder inside a
source tree. Every mode that reads files, commits or a text reports each line that equals a line of a notes file there, as
`where:line [notes line]`: lines of 60 or more characters that hold a digit, in any case and spacing. Without the
default folder it prints `notes: not available` and checks the rest.

The history modes read each commit's author, committer and message, and every blob and path it brings, once each. The
identity rule: both mails are GitHub noreply addresses and both times are in UTC, else i1 (mail), i2 (time zone) or
i3 (a commit GitHub itself wrote, whose author is the account's profile name).

--push takes what the server already has from the server alone: the remote ids on git's ref lines. This clone's
refs/remotes can describe another repository (`git remote set-url`). A new branch is therefore read from its root.

Text and entries are compared in Unicode's NFKC form without invisible format characters (soft hyphen, zero-width
space), so a decomposed file name or fullwidth letters are found. What the check does not see:
  - a name with its accents removed, or written with look-alike letters of another script;
  - a string that is encoded (percent, base64, hex, HTML entities, JSON \\u escapes) or split over two lines;
  - the inside of an image, or of raw zlib data, which has no reliable magic number (zip, gzip, bz2, xz, lzma, 7z,
    zstd and tar are refused as `cannot be scanned`);
  - by a generic pattern, because of too many false hits: IPv6 addresses, MAC addresses without separators, `.local`
    host names, `~name` home folders. The local list finds the ones it holds.
A submodule is refused on purpose (exit 2): its content would be published unread.

Prints `where: kind [pattern id]` per hit (`where [account value]` or `where [notes line]` for those), never the
matched text, then the summary lines. A path or ref name that itself matches is withheld, unless it is only a notes
path. Exit 0: nothing found; 1: found, or the identity rule broken; 2: bad use, unreadable input, git failing,
malformed list, values, reply values or allow file, a notes folder that is refused, a line that cannot be allowed;
3: --require-local without a usable list, without a login in the values file or a number in the reply values
file; --require-notes without notes; on a machine with account data any of these, files of numbers that are out of
date, a list that lost entries or is out of date, or a GAMELAB_WORK_DIR that leads away from the data. The message names
the command that cures it.
Standard library only; it runs under the system Python (3.9).
"""
import argparse
import collections
import fnmatch
import glob
import hashlib
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata

# {(repository path, pattern id): reason}: this pattern may stand in the content of this file.
ALLOWED = {
    ("third_party/adb_auto_player/scripts/extract_frames.py", "g1"):
        "upstream's text, vendored verbatim (docs: third_party/README.md); checked against the packaged copy "
        "2026-12-23",
    ("scripts/check_personal.py", "g10"): "defines the notes paths and says what they are",
    ("tests/test_check_personal.py", "g10"): "plants notes paths, to show that they are found",
}

# The files that live in the notes folder (docs/data-policy.md). `*` matches a `/` too.
NOTES_PATHS = ("docs/findings.md", "docs/journal.md", "docs/leads.md", "docs/leads/*", "docs/sim/history-plan.md",
               "docs/sim/speed-roadmap.md", "docs/mod/*", "docs/plans/*", "docs/reviews/*", "docs/split/*",
               "docs/*[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*")
NOTES_DIR_NAME = "gamelab-notes"  # as in gamelab.paths, which -I cannot import
NOTES_ID = "g10"
NOTES_IN_TEXT = "|".join([*(re.escape(p) for p in NOTES_PATHS if "*" not in p), "docs/leads/",
                          r"docs/[\w./-]*[0-9]{4}-[0-9]{2}-[0-9]{2}"])
NOTES_LINE = "notes line"  # its id in ALLOWED
MIN_NOTES_LINE = 60

PLACEHOLDERS = {"runner", "user", "you", "name", "me", "example", "x", "USERNAME"}
SEGMENT = r"""([^\s/\\"'`()<>|:;,*?\[\]{}$][^\s/\\"'`()<>|:;,*?\[\]{}]*)"""  # so <name> and $NAME are no match
TLDS = set("com org net edu gov io dev app me co ai info biz xyz uk us ca au nz de fr nl be ch at it es pt se no dk "
           "fi pl cz ie jp kr cn tw hk sg in br mx ru eu tv cc gg".split())
MAIL_OK = re.compile(r"noreply@(?:anthropic|github)\.com|.*@users\.noreply\.github\.com|.*@example\.(?:com|org|net)",
                     re.IGNORECASE)
IP_OK = {"1.1.1.1", "8.8.8.8", "8.8.4.4", "1.2.3.4", "5.6.7.8", "100.64.0.1"}
CGNAT = ipaddress.ip_network((0x64400000, 10))  # as a number: written out, it would be a hit of g4
OWNERS_OK = {"adbautoplayer", "gogo", "torvalds", "astral-sh", "actions", "nationalsecurityagency", "adoptium", "cli"}


def _named(m, extra=()):
    name = m.group(1).rstrip(".")
    return any(c.isalnum() for c in name) and name not in PLACEHOLDERS and name not in extra


def _real_ip(m):
    try:
        ip = ipaddress.ip_address(m.group(1))
    except ValueError:
        return False
    # is_global is false for private networks and for the documentation ranges of RFC 5737.
    return m.group(1) not in IP_OK and (ip in CGNAT or (ip.is_global and not ip.is_multicast))


def _in_this_docs(m):
    """False for a dated name under the work folder's `docs/` or in the http(s) address of a site but GitHub."""
    if not m.group()[-1].isdigit():
        return True
    before = re.split(r"[\s`'\"()<>,|;]", m.string[m.string.rfind("\n", 0, m.start()) + 1:m.start()])[-1]
    host = re.search(r"https?://([^/]*)", before, re.IGNORECASE)
    return not (re.search(r"(?:^|\W)(?:WORK|afk-work)/$", before) or host and "github" not in host.group(1).lower())


def _not_midnight(m):
    """The game's own schedule is written as 00:00 UTC."""
    return set(m.group("dated") or m.group("zoned")) - set("0:.") != set()


TIME = r"(?:[01]?[0-9]|2[0-3]):[0-5][0-9](?::[0-5][0-9](?:\.[0-9]+)?)?"
DATE = (r"(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2} (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]{0,6}\.?,? "
        r"[0-9]{4})")
ZONE = r"(?:utc|gmt|z|[ap]m|[ap]\.m|local|[+-](?:0[0-9]|1[0-4]):?(?:00|15|30|45))"

# `rx` finds candidates in `text` (casefolded first when `fold`), `keep` decides on each match, and `sample` is what
# --selftest plants. The generic samples are written in two pieces, so that this file does not match itself.
Pattern = collections.namedtuple("Pattern", "id kind rx keep fold sample")

GENERIC = [
    Pattern("g1", "home path with a user name",
            re.compile(r"(?:(?i:/users/)|/home/|(?i:[a-z]:[\\/]+users[\\/]+))" + SEGMENT),
            _named, False, "/Users/" "sampleperson/x"),
    Pattern("g2", "mounted volume name", re.compile(r"/Volumes/" + SEGMENT),
            lambda m: _named(m, ("DRIVE",)), False, "/Volumes/" "SAMPLEDISK/x"),
    Pattern("g3", "e-mail address",
            re.compile(r"(?<![\w.+%-])[\w.+%-]+@(?:[A-Za-z0-9-]+\.)+([A-Za-z]{2,})(?![\w-])"),
            lambda m: m.group(1).lower() in TLDS and not MAIL_OK.fullmatch(m.group(0)), False,
            "sample.person" "@sample-mail.com"),
    Pattern("g4", "public or CGNAT IP address",
            re.compile(r"(?<![\w.-])([0-9]{1,3}(?:\.[0-9]{1,3}){3})(?![\w-]|\.[0-9])"), _real_ip, False, "9.9." "9.10"),
    Pattern("g5", "tailnet name", re.compile(r"(?<![\w-])([\w-]+)\.ts\.net(?![\w-])", re.IGNORECASE),
            lambda m: m.group(1).lower() not in ("example", "tail0000"), False, "box.sample-net" ".ts.net"),
    Pattern("g6", "default Windows machine name", re.compile(r"(?<![A-Za-z0-9])(?:DESKTOP|LAPTOP|WIN)-[A-Z0-9]{5,}"),
            None, False, "DESKTOP-" "SAMPLE1"),
    Pattern("g7", "GitHub owner",
            re.compile(r"(?:api\.github\.com/repos|(?<!api\.)github\.com|githubusercontent\.com)/([a-z0-9][a-z0-9-]*)"
                       r"|(?<![a-z0-9-])([a-z0-9][a-z0-9-]*)\.github\.io(?![a-z0-9-])", re.IGNORECASE),
            lambda m: (m.group(1) or m.group(2)).lower() not in OWNERS_OK, False, "github.com/" "sample-owner/x"),
    Pattern("g8", "MAC address",
            re.compile(r"(?<![\w:-])[0-9A-Fa-f]{2}([:-])(?:[0-9A-Fa-f]{2}\1){4}[0-9A-Fa-f]{2}(?![\w:-])"),
            None, False, "02:00:5e:" "10:00:01"),
    Pattern("g9", "time of day of an event",
            re.compile(rf"(?<![\w-]){DATE}[^0-9\n]{{1,6}}(?P<dated>{TIME})(?![0-9]|:[0-9])"
                       rf"|(?<![\w:.])(?P<zoned>{TIME})\s?{ZONE}(?!\w)", re.IGNORECASE),
            _not_midnight, False, "2026-01-02 03:04 UTC"),
    Pattern(NOTES_ID, "notes path", re.compile(rf"(?<!NOTES/)(?:{NOTES_IN_TEXT})"),
            _in_this_docs, False, "docs/findings.md"),
]
PROSE_ONLY = "g9"  # in a file, this one is for Markdown

NOREPLY = re.compile(r".+@users\.noreply\.github\.com", re.IGNORECASE)
CO_AUTHOR = "noreply@" "anthropic.com"
GITHUB_ITSELF = "noreply@" "github.com"
IDENT = re.compile(r"(.*?) ?<(.*)> -?[0-9]+ ([+-][0-9]{4})", re.DOTALL)  # as in a commit object and `git var`
SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")

# What ends a whole word: anything but a Latin letter or a digit. Not every Unicode letter, or a name written inside
# Chinese text, or beside the noise of a binary file read as UTF-16, would be missed.
WORD_CHAR = r"[0-9A-Za-z\u00c0-\u024f]"
MIN_LITERAL = 4      # shorter matches ordinary text by chance
MIN_SUBSTRING = 6    # shorter is matched as a whole word only


MIN_NUMBER = 6       # a shorter number would match unrelated numbers all over the tree

# What --seed finds that names no one: it goes to the candidates, not to the list. Compared in lower case with
# spaces for `-` and `_`.
NOT_PERSONAL = {
    "localhost", "local", "github", "claude", "anthropic", "noreply", "users", "user", "staff", "admin", "root",
    "macbook", "macbook air", "macbook pro", "macbookair", "macbookpro", "mac mini", "macmini", "mac studio", "imac",
    "iphone", "ipad", "android", "windows", "gmail", "googlemail", "outlook", "hotmail", "icloud", "yahoo", "proton",
    "code",  # half of the author name an agent app gives its checkpoint commits
    "protonmail", "example", CO_AUTHOR, GITHUB_ITSELF, "users.noreply.github.com",
}
TAILSCALE_APP = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"


class ListError(Exception):
    """A malformed local list or values file. The message names the line, never its text."""


class Unusable(Exception):
    """Input a history mode cannot work from (exit 2). The message quotes none of it."""


def visible(text):
    """`text` in NFKC form, without the format characters that no one sees."""
    if text.isascii():
        return text
    return unicodedata.normalize("NFKC", "".join(c for c in text if unicodedata.category(c) != "Cf"))


def main_checkout(root=None):
    """The outermost folder at or above this repository that holds `.analysis-root`; its siblings are the game and
    work folders. A copy of scripts/check_no_game_data.py main_checkout: -I cannot import a sibling script. A test
    holds the two to the same answers."""
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    found, d = root, root
    while True:
        parent = os.path.dirname(d)
        if parent == d:
            return found
        d = parent
        if os.path.isfile(os.path.join(d, ".analysis-root")):
            found = d


def work_folder():
    work = os.environ.get("GAMELAB_WORK_DIR")
    return os.path.expanduser(work) if work else default_work_folder()


def key_file(variable, name):
    explicit = os.environ.get(variable)
    return os.path.expanduser(explicit) if explicit else os.path.join(work_folder(), "keys", name)


def list_path():
    return key_file("GAMELAB_PERSONAL_LIST", "personal.list")


def parse_list(data):
    """(patterns, allowed strings) of the list's bytes; ListError when a line is malformed."""
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    patterns, allow, seen = [], [], set()
    for number, raw in enumerate(data.split(b"\n"), 1):
        try:
            line = "".join(c for c in raw.decode("utf-8") if unicodedata.category(c) != "Cf").strip()
        except UnicodeDecodeError:
            raise ListError(f"line {number}: not UTF-8") from None
        if not line or line.startswith("#"):
            continue
        if not line.isprintable():
            raise ListError(f"line {number}: holds a control character")
        form, value = "", line
        for prefix in ("word:", "re:", "allow:"):
            if line.startswith(prefix):
                form, value = prefix, line[len(prefix):].strip()
        if form not in ("re:", "allow:"):  # NFKC could turn a letter of an expression into syntax
            value = visible(value)
        key = (form, value if form in ("re:", "allow:") else value.casefold())
        if key in seen:
            continue
        seen.add(key)
        if form == "re:":
            try:
                rx = re.compile(value, re.IGNORECASE)
            except (re.error, OverflowError, RecursionError):
                raise ListError(f"line {number}: not a valid regular expression") from None
            if rx.search(""):
                raise ListError(f"line {number}: a regular expression that matches the empty text")
            patterns.append(Pattern(f"L{number}", "listed string", rx, None, False, None))
            continue
        if len(value) < MIN_LITERAL:
            raise ListError(f"line {number}: shorter than {MIN_LITERAL} characters (use re: if it is meant)")
        if form == "allow:":
            allow.append(value)
            continue
        rx = re.escape(value.casefold())
        if form == "word:" or len(value) < MIN_SUBSTRING:
            rx = f"(?<!{WORD_CHAR}){rx}(?!{WORD_CHAR})"
        patterns.append(Pattern(f"L{number}", "listed string", re.compile(rx), None, True, value))
    return patterns, allow


def load_list():
    """parse_list() of the local list; nothing when there is no such file."""
    try:
        with open(list_path(), "rb") as f:
            data = f.read()
    except (FileNotFoundError, NotADirectoryError):
        return [], []
    except OSError as e:
        raise ListError(f"cannot be read ({type(e).__name__})") from None
    return parse_list(data)


# `one` finds a hit alone (rule `account value`); `logins` holds each login's numbers for the rule `account values`.
Values = collections.namedtuple("Values", "one logins every")
ONE, SEVERAL = "account value", "account values"  # their ids in ALLOWED
NUMBER = re.compile("[0-9]+(?:[,_][0-9]+)*")
THOUSANDS = re.compile("[0-9]{1,3}(?:,[0-9]{3})+")
JOINED = re.compile(WORD_CHAR + "|_")


def long_number(text):
    """The rule `account value`: 5 or more digits, 4 or more before the trailing zeros."""
    return len(text) >= 5 and len(text.rstrip("0")) >= 4


def parse_values(data):
    """The Values of a values file's bytes; ListError when a line holds anything but numbers."""
    logins = []
    for number, raw in enumerate(data.split(b"\n"), 1):
        tokens = raw.split()
        if not all(re.fullmatch(b"[0-9]+", t) for t in tokens):
            raise ListError(f"line {number}: not numbers separated by spaces")
        logins.append(frozenset(t.decode("ascii") for t in tokens if len(t) >= 3 and len(t.rstrip(b"0")) >= 2))
    logins = [login for login in dict.fromkeys(logins) if login]
    every = frozenset().union(*logins)
    return Values(frozenset(filter(long_number, every)), logins, every)


def values_path(explicit=None):
    return explicit or key_file("GAMELAB_ACCOUNT_VALUES", "account-values.txt")


def allow_path(explicit=None):
    return os.path.splitext(values_path(explicit))[0] + ".allow"


def line_digest(path, text, line):
    """What an allow file holds for one line of `text`, the content of `path`."""
    return hashlib.sha256(f"{path}\n{text.split(chr(10))[line - 1].rstrip(chr(13))}"
                          .encode("utf-8", "surrogateescape")).hexdigest()


def load_allowed(explicit=None):
    """The digests in the allow file beside the values file; none when there is no such file."""
    try:
        with open(allow_path(explicit), "rb") as f:
            data = f.read()
    except (FileNotFoundError, NotADirectoryError):
        return frozenset()
    except OSError as e:
        raise ListError(f"cannot be read ({type(e).__name__})") from None
    digests = set()
    for number, line in enumerate(data.split(b"\n"), 1):
        if line.strip():
            m = re.fullmatch(rb"([0-9a-f]{64}) +\S.*", line.strip())
            if not m:
                raise ListError(f"line {number}: not a digest and a reason")
            digests.add(m.group(1).decode("ascii"))
    return frozenset(digests)


def load_values(explicit=None):
    """parse_values() of `explicit`, else of the default file; None when there is no default file."""
    try:
        with open(values_path(explicit), "rb") as f:
            data = f.read()
    except OSError as e:
        if explicit is None and isinstance(e, (FileNotFoundError, NotADirectoryError)):
            return None
        raise ListError(f"cannot be read ({type(e).__name__})") from None
    return parse_values(data)


def reply_path():
    return key_file("GAMELAB_REPLY_VALUES", "reply-values.txt")


def load_reply_values():
    """The numbers of the reply values file, one per line; None when there is no such file."""
    try:
        with open(reply_path(), "rb") as f:
            data = f.read()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as e:
        raise ListError(f"cannot be read ({type(e).__name__})") from None
    lines = data.split(b"\n")
    for number, line in enumerate(lines, 1):
        if line.strip() and not line.strip().isdigit():
            raise ListError(f"line {number}: not one number")
    return frozenset(filter(long_number, (line.strip().decode("ascii") for line in lines)))


def with_replies(values, replies):
    """`values` with the numbers of the replies, which are found alone and belong to no login; either may be None."""
    if not replies:
        return values
    values = values or Values(frozenset(), [], frozenset())
    return Values(values.one | replies, values.logins, values.every | replies)


SEED_LIST = "python3 -I scripts/check_personal.py --seed"
SEED_VALUES = f".venv/bin/python -m tools.accounts seeds, then {SEED_LIST} --seed-from WORK/keys/account-seeds.txt"
SEED_FROM = f"{SEED_LIST} --seed-from WORK/keys/account-seeds.txt"
SET_NOTES = "export GAMELAB_NOTES_DIR=FOLDER"
MIN_KEPT = 0.9  # of the local list's entries; the rule of `tools.accounts seeds` for its numbers
TEST_VARIABLE, TEST_SENTENCE = "GAMELAB_TEST_WORK_DIR", "a test planted this work folder and its data is made up"
# The folders of the work folder whose sub-folders each hold one capture or session of the accounts.
SESSIONS = ("captures*", "captures*/streams", "records/sessions", "modes/state", "arena/sessions",
            "macros/shots/*/streams", "snapshot/streams")


def default_work_folder():
    return os.path.join(os.path.dirname(main_checkout()), "afk-work")


def data_machine(work=None):
    """True when the work folder holds a game account's registry or uid."""
    try:
        names = os.listdir(os.path.join(work or work_folder(), "keys"))
    except (FileNotFoundError, NotADirectoryError):
        return False
    return "accounts.json" in names or any(name.endswith(".uid") for name in names)


def misled():
    """True when GAMELAB_WORK_DIR names a folder without account data on a machine whose default folder holds some."""
    return (bool(os.environ.get("GAMELAB_WORK_DIR")) and os.environ.get(TEST_VARIABLE) != TEST_SENTENCE
            and not data_machine() and data_machine(default_work_folder()))


def seeds_path():
    return os.path.join(work_folder(), "keys", "account-seeds.txt")


def seen_path():
    return list_path() + ".seen"


def load_seen():
    """(entries the list held, time in ns of the account seeds it was built from) as --seed wrote them, or None."""
    try:
        with open(seen_path(), encoding="ascii") as f:
            count, seeds = map(int, f.read().split())
        return count, seeds
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return None


def save_seen(count, seeds):
    part = f"{seen_path()}.{os.getpid()}.part"
    with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="ascii") as f:
        f.write(f"{count} {seeds}\n")
    os.replace(part, seen_path())


def list_trouble(local):
    """Why the local list is not the one this machine should have, with the cure; None when it is."""
    if not os.path.isfile(seeds_path()):
        return f"no account seeds for the local list. Run: {SEED_VALUES}"
    seen = load_seen()
    if seen is None:
        return f"no record of how many entries the local list had. Run: {SEED_FROM}"
    if seen[1] < os.stat(seeds_path()).st_mtime_ns:
        return f"the local list is older than the account seeds it is built from. Run: {SEED_FROM}"
    if len(local) < seen[0] * MIN_KEPT:
        return (f"the local list holds {len(local)} entries and had {seen[0]}. Put the lost lines back, or when they were "
                f"removed on purpose run: {SEED_LIST} --shrink")
    return None


def newest_session():
    """The time of the newest capture or session folder; None when there is none. shortcut: a folder's time changes when
    a file is added, not when one grows: what a running capture still writes is seen with its next file."""
    times = []
    for pattern in SESSIONS:
        for parent in glob.glob(os.path.join(glob.escape(work_folder()), pattern)):
            try:
                for entry in os.scandir(parent):
                    if entry.name != "streams" and entry.is_dir():
                        times.append(os.stat(entry.path).st_mtime)
            except (FileNotFoundError, NotADirectoryError):  # a file, or a folder that went away just now
                continue
    return max(times, default=None)


def out_of_date(*files):
    """True when one of `files`, which exist, is older than the newest session, or dated in the future, where no later
    capture could make it old."""
    times, newest = [os.stat(f).st_mtime for f in files], newest_session()
    return max(times) > time.time() + 60 or newest is not None and min(times) < newest


def nothing_to_compare(local, no_values, replies, explicit):
    """Why the check would be blind on a machine with account data, with the cure; None when it would not."""
    if not local:
        return f"no usable local list. Run: {SEED_LIST}"
    if no_values:
        return f"no values file with a login in it. Run: {SEED_VALUES}"
    if not replies:
        return f"no reply values file with a number in it. Run: {SEED_VALUES}"
    if out_of_date(values_path(explicit), reply_path()):
        return ("the accounts' numbers are older than the newest capture or session folder, or dated in the future. "
                f"Run: {SEED_VALUES}")
    return list_trouble(local)


def numbers_in(m):
    """The numbers of one NUMBER match, as they are written in a values file; none inside a word or a decimal."""
    text, start, end = m.string, m.start(), m.end()
    before, after = text[max(start - 2, 0):start], text[end:end + 2]
    if (JOINED.match(before[-1:]) or before[-1:] == "." and before != ".." or JOINED.match(after)
            or re.match(r"\.[0-9]", after)):
        return []
    whole = m.group().replace("_", "")
    return [whole.replace(",", "")] if THOUSANDS.fullmatch(whole) else whole.split(",")


def scan_values(text, values):
    """{(line number, rule): the values found} of `text`."""
    hits = {}
    for form in {text, visible(text)}:
        lines, line, at = collections.defaultdict(set), 1, 0
        for m in NUMBER.finditer(form):
            found = values.every.intersection(numbers_in(m))
            if found:
                line, at = line + form.count("\n", at, m.start()), m.start()
                lines[line] |= found
        for line, found in lines.items():
            alone = found & values.one
            together = set().union(*(found & login for login in values.logins if len(found & login) > 1))
            for rule, which in ((ONE, alone), (SEVERAL, together)):
                if which:
                    hits.setdefault((line, rule), set()).update(which)
    return hits


def is_notes_path(path):
    return any(fnmatch.fnmatchcase(path, p) for p in NOTES_PATHS)


def scan_path(path, patterns):
    """The patterns in a repository path."""
    hits = {p for _, p in scan_text(path, patterns)}
    return hits | {p for p in patterns if p.id == NOTES_ID and is_notes_path(path)}


def withheld(hits):
    """True when a path with these hits is not printed. A notes path names no one."""
    return any(p.id != NOTES_ID for p in hits)


# `paths` are the notes files, relative to their folder; `lines` their lines as notes_lines() gives them.
Notes = collections.namedtuple("Notes", "paths lines")


def notes_dir(explicit=None):
    """The notes folder, or None when it does not exist; Unusable for this repository or a folder inside a source
    tree. The rule of gamelab.paths.notes_dir(), which -I cannot import: the folder may hold the marker itself, as a
    clone of the archive does. A test holds the two to the same answers."""
    folder = explicit or os.environ.get("GAMELAB_NOTES_DIR")
    folder = os.path.realpath(os.path.expanduser(folder) if folder
                              else os.path.join(os.path.dirname(main_checkout()), NOTES_DIR_NAME))
    above = os.path.dirname(folder)
    while folder != os.path.realpath(main_checkout()) and not os.path.isfile(os.path.join(above, ".analysis-root")):
        if above == os.path.dirname(above):
            return folder if os.path.isdir(folder) else None
        above = os.path.dirname(above)
    raise Unusable("the notes folder is this repository, or inside a source tree")


def notes_lines(text):
    """{line as compared: its line numbers} for the lines of `text` long enough to be recognised."""
    out = collections.defaultdict(list)
    for number, line in enumerate(text.split("\n"), 1):
        if len(line) >= MIN_NOTES_LINE:
            line = " ".join(visible(line).casefold().split())
            if len(line) >= MIN_NOTES_LINE and re.search("[0-9]", line):
                out[line].append(number)
    return out


def load_notes(explicit=None):
    """The Notes of the notes folder, or None when there is none."""
    folder = notes_dir(explicit)
    if folder is None:
        return None
    paths, lines = set(), set()
    for top, folders, names in os.walk(folder):
        folders[:] = [f for f in folders if f != ".git"]
        for name in names:
            path = os.path.relpath(os.path.join(top, name), folder).replace(os.sep, "/")
            if is_notes_path(path):
                paths.add(path)
                try:
                    data = read_working(os.path.join(top, name))
                except OSError as e:
                    raise Unusable(f"a notes file cannot be read ({type(e).__name__})") from None
                for text in texts_of(data):
                    lines.update(notes_lines(text))
    return Notes(paths, lines)


def scan_text(text, patterns):
    """The hits in `text` as a set of (line number, pattern)."""
    hits = set()
    # As written too: taking out a zero-width space can join a short word to the one beside it.
    for form in {text, visible(text)}:
        folded = form.casefold()
        for p in patterns:
            body = folded if p.fold else form
            for m in p.rx.finditer(body):
                if p.keep is None or p.keep(m):
                    hits.add((body.count("\n", 0, m.start()) + 1, p))
    return hits


def is_archive(data):
    return (data[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08") or data[:2] == b"\x1f\x8b"
            or re.match(rb"BZh[1-9]", data) is not None or data[257:262] == b"ustar"
            or data.startswith((b"\xfd7zXZ\x00", b"]\x00\x00", b"7z\xbc\xaf\x27\x1c", b"\x28\xb5\x2f\xfd")))


def texts_of(data):
    """Bytes read as UTF-8 and, when they can hold UTF-16, as that at both alignments (the odd one also reads
    big-endian ASCII)."""
    yield data.decode("utf-8", "replace")
    if b"\0" in data or data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        for start in (0, 1):
            yield data[start:].decode("utf-16-le", "replace")


def scan_data(data, patterns):
    """scan_text() of bytes."""
    return set().union(*(scan_text(text, patterns) for text in texts_of(data)))


class Report:
    """Prints the hits and counts what the summary needs."""

    def __init__(self, patterns, allow=(), values=None, notes=None, with_notes=False,
                 allowed_lines=frozenset()):
        self.patterns = patterns
        self.values = values
        self.allowed_lines = allowed_lines  # load_allowed()
        self.used = set()                   # those of them that allowed a hit
        self.found_values = set()
        self.value_files = set()
        self.notes = notes
        self.with_notes = with_notes    # False in a mode that has no notes line
        self.found_notes = set()
        self.notes_files = set()        # where a notes line was found
        self.paths = set()              # every path scanned
        self.allow = sorted(allow, key=len, reverse=True)
        self.found = set()
        self.unscanned = 0
        self.unreadable = 0
        self.broken = 0     # identities that break the rule
        self.commits = 0
        self.clean = 0      # commits whose identities keep the rule

    def hits(self, where, hits):
        for line, p in sorted(hits, key=lambda h: (h[0], h[1].id)):
            print(f"{where}{f':{line}' if line else ''}: {p.kind} [{p.id}]")
            self.found.add(p.id)

    def allowed_here(self, paths, text, line):
        """True when the allow file holds this line for every path of the content."""
        digests = {line_digest(path, text, line) for path in paths} if self.allowed_lines else set()
        if not digests or not digests <= self.allowed_lines:
            return False
        self.used |= digests
        return True

    def content(self, where, texts, patterns=None, allowed=lambda _: False, paths=()):
        """The hits in every text of `texts`, readings of one content: patterns and account values."""
        hits, numbers, copied = set(), {}, collections.defaultdict(set)
        for text in texts:
            hits |= scan_text(text, self.patterns if patterns is None else patterns)
            for at, found in (scan_values(text, self.values) if self.values else {}).items():
                if not allowed(at[1]) and not self.allowed_here(paths, text, at[0]):
                    numbers.setdefault(at, set()).update(found)
            for line, at in (notes_lines(text) if self.notes else {}).items():
                if line in self.notes.lines:
                    for number in at:
                        copied[number].add(line)
        self.hits(where, {h for h in hits if not allowed(h[1].id)})
        for (line, rule), found in sorted(numbers.items()):
            print(f"{where}:{line} [{rule}]")
            self.found_values |= found
            self.value_files.add(where)
        for line, found in sorted(copied.items()):
            if not allowed(NOTES_LINE):
                print(f"{where}:{line} [{NOTES_LINE}]")
                self.found_notes |= found
                self.notes_files.add(where)

    def data(self, where, data, paths=()):
        """`paths`: every path these bytes are stored under. ALLOWED must hold for all of them."""
        self.paths.update(paths)
        def allowed(pattern_id):
            return bool(paths) and all((p, pattern_id) in ALLOWED for p in paths)
        if is_archive(data):
            if not allowed("archive"):
                print(f"{where}: cannot be scanned [archive]")
                self.unscanned += 1
            return
        prose = not paths or any(p.lower().endswith(".md") for p in paths)
        patterns = [p for p in self.patterns if prose or p.id != PROSE_ONLY]
        self.content(where, texts_of(data), patterns, allowed, paths)

    def file(self, label, number, path, read, submodule=False):
        """One file: its path, then what read() returns."""
        path_as_stored = path.replace(os.sep, "/")
        in_path = scan_path(path_as_stored, self.patterns)
        where = f"{label} #{number} (path withheld)" if withheld(in_path) else path
        self.hits(f"{where}, in its path", {(0, p) for p in in_path})
        if submodule:
            print(f"{where}: a submodule, refused on purpose: its content would be published unread", file=sys.stderr)
            self.unreadable += 1
            return
        try:
            data = read()
        except (OSError, subprocess.CalledProcessError) as e:
            print(f"{where}: cannot read ({type(e).__name__})", file=sys.stderr)  # str(e) would hold the path
            self.unreadable += 1
            return
        self.data(where, data, (path_as_stored,))

    def ref(self, label, number, name):
        self.hits(f"{label} #{number} (name withheld)", {(0, p) for _, p in scan_text(name, self.patterns)})

    def identity_field(self, where, text):
        """True when `text` holds no pattern once the `allow:` strings are blanked."""
        for allowed in self.allow:
            text = text.replace(allowed, " ")
        hits = {(0, p) for _, p in scan_text(text, self.patterns)}
        self.hits(where, hits)
        return not hits

    def identity(self, where, idents):
        """True when every (role, `name <mail> seconds offset`) keeps the identity rule and holds no pattern."""
        fields = []
        for role, raw in idents:
            m = IDENT.fullmatch(raw)
            fields.append((role, *(m.groups() if m else (raw, "", ""))))  # unreadable: it breaks the rule
        one_is_noreply = any(NOREPLY.fullmatch(mail) for _, _, mail, _ in fields)
        ok = True
        for role, name, mail, zone in fields:
            if role == "committer" and mail.lower() == GITHUB_ITSELF:
                print(f"{where}, {role} mail: server-side commit [i3]")
                ok = False
            elif not (NOREPLY.fullmatch(mail) or one_is_noreply and mail.lower() == CO_AUTHOR):
                print(f"{where}, {role} mail: not a GitHub noreply address [i1]")
                ok = False
            if zone != "+0000":
                print(f"{where}, {role} time: not in UTC [i2]")
                ok = False
            for field, text in (("name", name), ("mail", mail)):
                ok = self.identity_field(f"{where}, {role} {field}", text) and ok
        self.broken += not ok
        return ok

    def finish(self, scanned, identity=False, title="personal check"):
        tail = f", {self.unscanned} cannot be scanned" if self.unscanned else ""
        print(f"{title}: {len(self.found)} of {len(self.patterns)} patterns found in {scanned}{tail}")
        if self.values:
            print(f"account values: {len(self.found_values)} of {len(self.values.every)} values found in "
                  f"{len(self.value_files)} files ({len(self.values.logins)} logins; "
                  f"{len(self.used)} lines allowed locally)")
        if self.notes:
            print(f"notes: {len(self.notes.paths & self.paths)} of {len(self.notes.paths)} notes files in "
                  f"the tree, {len(self.found_notes)} of {len(self.notes.lines)} notes lines found in "
                  f"{len(self.notes_files)} files")
        elif self.with_notes:
            print("notes: not available")
        if identity:
            print(f"identity: {self.clean} of {self.commits} commits noreply and UTC")
        if self.found or self.found_values or self.found_notes or self.unscanned or self.broken:
            return 1
        return 2 if self.unreadable else 0


def git(args, cwd=None, stdin=None):
    # No replacement objects: they stand in for what a push really sends.
    return subprocess.run(["git", "--no-replace-objects", *args], capture_output=True, check=True, cwd=cwd,
                          input=stdin).stdout


def git_list(args, cwd):
    return [p for p in git(args, cwd).decode("utf-8", "surrogateescape").split("\0") if p]


def read_working(path):
    """A file as git would store it: a symbolic link is its target's text."""
    if os.path.islink(path):
        return os.fsencode(os.readlink(path))
    with open(path, "rb") as f:
        return f.read()


def top_folder():
    return os.fsdecode(git(["rev-parse", "--show-toplevel"]).rstrip(b"\r\n"))


def path_in(top, given):
    """`given` relative to `top`; it starts with `..` when it is outside."""
    full = os.path.join(os.path.realpath(os.path.dirname(os.path.abspath(given))), os.path.basename(given))
    return os.path.relpath(full, os.path.realpath(top))


def check_files(report, staged=False, paths=()):
    """Scan the staged, the named or all tracked files; how many there were."""
    # From the top folder: `git ls-files` in a sub-folder lists only that folder.
    top = top_folder()
    submodules = {entry.partition("\t")[2] for entry in git_list(["ls-files", "-s", "-z"], top)
                  if entry.startswith("160000 ")}
    if staged:
        label = "staged file"
        names = git_list(["diff", "--cached", "--name-only", "--diff-filter=ACMRT", "-z"], top)
        for n, name in enumerate(names, 1):
            report.file(label, n, name, lambda: git(["cat-file", "blob", f":0:{name}"], top), name in submodules)
    elif paths:
        names = paths
        for n, given in enumerate(names, 1):
            inside = path_in(top, given)
            # Outside the repository the folder is this machine's own and is not published: only the name counts.
            name = os.path.basename(given) if inside.startswith(os.pardir) else inside
            report.file("file", n, name, lambda: read_working(given), name in submodules)
    else:
        names = git_list(["ls-files", "-z"], top)
        for n, name in enumerate(names, 1):
            report.file("tracked file", n, name, lambda: read_working(os.path.join(top, name)), name in submodules)
    return len(names)


def cat_file(shas):
    """(sha, content) of each object, one at a time: a whole history does not fit in memory."""
    args = ["git", "--no-replace-objects", "cat-file", "--batch"]
    with tempfile.TemporaryFile() as wanted:
        wanted.write("".join(f"{s}\n" for s in shas).encode("ascii"))
        wanted.seek(0)
        with subprocess.Popen(args, stdin=wanted, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            for sha in shas:
                header = proc.stdout.readline().split()
                if len(header) != 3:
                    raise Unusable("git cannot read an object of the range")
                yield sha, proc.stdout.read(int(header[2]))
                proc.stdout.read(1)


def tree_entries(data, sha_bytes):
    """(name, sha) of each entry of a raw tree object: `mode name NUL sha`."""
    at = 0
    while at < len(data):
        nul = data.index(b"\0", at)
        end = nul + 1 + sha_bytes
        yield data[at:nul].split(b" ", 1)[1].decode("utf-8", "surrogateescape"), data[nul + 1:end].hex()
        at = end


def split_object(data):
    """({role: identity}, the other headers, the message) of a raw commit or tag object."""
    head, _, message = data.partition(b"\n\n")
    idents, rest = {}, []
    for line in head.split(b"\n"):
        key, _, value = line.partition(b" ")
        role = key.decode("ascii", "replace")
        if role in ("author", "committer", "tagger") and role not in idents:
            idents[role] = value.decode("utf-8", "replace")
        elif role not in ("tree", "parent", "object", "type"):
            rest.append(line)
    return idents, b"\n".join(rest), message


def check_history(report, revs):
    """Scan the commits of `git rev-list revs` and every blob and path they bring, once each; how many blobs."""
    # A path is read from the tree objects: rev-list names one path per blob, and a blob can have several.
    in_order = []   # (sha, the newest commit of the range that holds it, its path)
    listed = git(["rev-list", "--objects", "--in-commit-order", *revs, *([] if "--" in revs else ["--"])])
    for line in listed.decode("utf-8", "surrogateescape").split("\n"):
        sha, _, path = line.partition(" ")
        if SHA.fullmatch(sha):
            in_order.append((sha, path))
        # else: the end, or the rest of a path that holds a line break (the trees give it whole)
    checked = git(["cat-file", "--batch-check"], stdin="".join(f"{s}\n" for s, _ in in_order).encode("ascii"))
    kinds = [line.split()[1].decode("ascii") for line in checked.splitlines()]
    commit, holder, tree_path = "", {}, {}
    for (sha, path), kind in zip(in_order, kinds):
        commit = sha if kind == "commit" else commit
        holder[sha] = f"commit {commit[:12]}"
        tree_path[sha] = path
    kind_of = {sha: kind for (sha, _), kind in zip(in_order, kinds)}
    if len(kinds) != len(in_order) or set(kind_of.values()) - {"commit", "tree", "blob", "tag"}:
        raise Unusable("git cannot read an object of the range")

    blob_paths, path_hits = collections.defaultdict(list), {}
    for sha, data in cat_file([s for s, kind in kind_of.items() if kind != "blob"]):
        where = holder[sha]
        if kind_of[sha] == "tree":
            for name, entry in tree_entries(data, len(sha) // 2):
                folder = tree_path[sha]
                path = f"{folder}/{name}" if folder else name
                blob_paths[entry].append(path)
                if path in path_hits:
                    continue
                path_hits[path] = scan_path(path, report.patterns)
                # What the folder's own path already showed is not said again for everything in it.
                new = path_hits[path] - path_hits.get(folder, set())
                shown = f"object {entry[:12]} (path withheld)" if withheld(path_hits[path]) else path
                report.hits(f"{where}, {shown}, in its path", {(0, p) for p in new})
            continue
        idents, headers, message = split_object(data)
        if kind_of[sha] == "commit":
            report.commits += 1
            report.clean += report.identity(where, [(r, idents.get(r, "")) for r in ("author", "committer")])
        else:
            where = f"tag {sha[:12]}"
            report.identity(where, [("tagger", idents.get("tagger", ""))])
        report.content(f"{where}, header", texts_of(headers))
        report.content(f"{where}, message", texts_of(message))

    blobs = [s for s, kind in kind_of.items() if kind == "blob"]
    for sha, data in cat_file(blobs):
        paths = blob_paths[sha]
        shown = next((p for p in paths if not withheld(path_hits[p])), None)
        report.data(f"{holder[sha]}, {shown or f'object {sha[:12]} (path withheld)'}", data, paths)
    return len(blobs)


def is_none(sha):
    """The all-zero id, by which git and GitHub say `no such commit`."""
    return not sha.strip("0")


def pushed(report, lines):
    """The rev-list arguments for the ref lines of a pre-push hook, and how many remote ref names it scanned."""
    shas, there, refs = [], [], 0
    for line in lines:
        parts = line.split(" ")
        if len(parts) != 4 or not SHA.fullmatch(parts[1]) or not SHA.fullmatch(parts[3]):
            raise Unusable("standard input is not what git gives a pre-push hook")
        if is_none(parts[1]):  # a deletion sends nothing
            continue
        shas.append(parts[1])
        there.append(parts[3])
        refs += 1
        report.ref("pushed ref", refs, parts[2])
    # Never `--remotes=NAME`: those refs may come from another repository. An id this clone lacks, the all-zero one
    # of a new branch included, tells nothing about what the server has.
    present = git(["cat-file", "--batch-check"], stdin="".join(f"{s}\n" for s in there).encode("ascii")).splitlines()
    known = [s for s, line in zip(there, present) if not line.endswith(b" missing")]
    return (shas + ["--not", *known] if shas else []), refs


def event_range():
    """The rev-list arguments for the commits of the GitHub event this job runs for."""
    try:
        with open(os.environ.get("GITHUB_EVENT_PATH", ""), encoding="utf-8") as f:
            event = json.load(f)
        if "pull_request" in event:
            old, new = event["pull_request"]["base"]["sha"], event["pull_request"]["head"]["sha"]
        else:
            old, new = event["before"], event["after"]
        if not SHA.fullmatch(old) or not SHA.fullmatch(new) or is_none(new):
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        raise Unusable("GITHUB_EVENT_PATH names no pull_request or push event with a range of commits") from None
    return [new] if is_none(old) else [new, "--not", old]


def check_identity(report):
    idents = [(role, git(["var", f"GIT_{role.upper()}_IDENT"]).decode("utf-8", "replace").rstrip("\n"))
              for role in ("author", "committer")]
    good = sum([report.identity("next commit", [ident]) for ident in idents])
    print(f"identity: {good} of 2 (author, committer) noreply and UTC")
    return 0 if good == 2 else 1


def run_history(args, report):
    if args.ci or args.all_refs:
        if git(["rev-parse", "--is-shallow-repository"]).strip() != b"false":
            raise Unusable("a shallow clone lacks commits: fetch-depth: 0 needed")
    files = refs = 0
    if args.ci:
        revs = event_range()
        files = check_files(report)
    elif args.all_refs:
        revs = ["--all"]
        names = git(["for-each-ref", "--format=%(refname)"]).decode("utf-8", "surrogateescape").splitlines()
        for name in names:
            if not name.startswith("refs/remotes/"):
                refs += 1
                report.ref("ref", refs, name)
    elif args.push:
        lines = sys.stdin.buffer.read().decode("utf-8", "surrogateescape").splitlines()
        revs, refs = pushed(report, lines)
    else:
        revs = args.commits
    if revs:
        files += check_history(report, revs)
    return report.finish(f"{files} files, {report.commits} commits, {refs} ref names", identity=True)


def example_of(regex):
    """A text that a `re:` entry should match, for --selftest: the first choice of every alternative. Look-arounds
    and back-references are left out, so an entry built on them may come back undetected, never wrongly detected."""
    try:
        from re import _parser as parser  # Python 3.11 and newer
    except ImportError:
        import sre_parse as parser

    def one_of(items):
        kinds = {str(op): arg for op, arg in items}
        negated = "NEGATE" in kinds
        rx = re.compile("[" + "".join(
            {"LITERAL": lambda a: re.escape(chr(a)),
             "RANGE": lambda a: f"{re.escape(chr(a[0]))}-{re.escape(chr(a[1]))}",
             "CATEGORY": lambda a: {"DIGIT": r"\d", "NOT_DIGIT": r"\D", "SPACE": r"\s", "NOT_SPACE": r"\S",
                                    "WORD": r"\w", "NOT_WORD": r"\W"}[str(a).replace("CATEGORY_", "")],
             "NEGATE": lambda a: "^"}[str(op)](arg) for op, arg in items) + "]")
        first = [chr(arg) for op, arg in items if str(op) == "LITERAL"]
        choices = first if first and not negated else map(chr, [*range(97, 123), *range(32, 0x3000)])
        return next(c for c in choices if rx.match(c))

    def build(tokens):
        out = ""
        for op, arg in tokens:
            op = str(op)
            if op == "LITERAL":
                out += chr(arg)
            elif op == "NOT_LITERAL":
                out += "b" if chr(arg) in "aA" else "a"
            elif op == "ANY":
                out += "a"
            elif op == "IN":
                out += one_of(arg)
            elif op in ("MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT"):
                out += build(arg[2]) * arg[0]
            elif op == "SUBPATTERN":
                out += build(arg[-1])
            elif op == "ATOMIC_GROUP":
                out += build(arg)
            elif op == "BRANCH":
                out += build(arg[1][0])
        return out
    return build(parser.parse(regex))


def detects_itself(pattern, patterns):
    """True when a text that holds only this pattern's sample is reported under the pattern's own id."""
    planted = pattern.sample
    if planted is None:
        try:
            planted = example_of(pattern.rx.pattern)
        except (KeyError, StopIteration):  # a construct example_of() does not know
            return False
    return pattern.id in {p.id for _, p in scan_data(planted.encode("utf-8"), patterns)}


def selftest(local):
    missed = [p for p in local + GENERIC if not detects_itself(p, local + GENERIC)]
    for p in missed:
        print(f"not detected: {p.kind} [{p.id}]")
    lost = sum(p in local for p in missed)
    print(f"selftest: {len(local) - lost} of {len(local)} local and {len(GENERIC) - len(missed) + lost} of "
          f"{len(GENERIC)} generic patterns detected")
    rules = [rule for rule, planted in ((ONE, "x 98,765 x"), (SEVERAL, "x 734 x 612 x"))
             if list(scan_values(planted, parse_values(b"98765 734 612"))) == [(1, rule)]]
    print(f"selftest: {len(rules)} of 2 account value rules detected")
    return 1 if missed or len(rules) != 2 else 0


def tool(*command):
    """What a command prints, or None when it is missing or fails."""
    try:
        done = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return None if done.returncode else done.stdout.decode("utf-8", "replace")


# (gh api arguments, jq filter): each prints one JSON list per text holder, [kind, number, id, author, texts], where
# `texts` maps a label to a text. gh puts the current repository in {owner}/{repo} and follows every page.
REST = "repos/{owner}/{repo}"
HOSTED = [
    ((REST,), '["repository", null, null, null, ({description, homepage}'
              ' + ([(.topics // [])[] | {("topic " + .): .}] | add // {}))]'),
    ((f"{REST}/issues?state=all&per_page=100", "--paginate"),
     '.[] | [(if .pull_request then "pull request" else "issue" end), .number, null, .user.login, {title, body}]'),
    ((f"{REST}/issues/comments?per_page=100", "--paginate"),
     '.[] | ["issue", (.issue_url | split("/") | last), .id, .user.login, {comment: .body}]'),
    ((f"{REST}/pulls/comments?per_page=100", "--paginate"),
     '.[] | ["pull request", (.pull_request_url | split("/") | last), .id, .user.login, {"review comment": .body}]'),
    ((f"{REST}/comments?per_page=100", "--paginate"),
     '.[] | ["commit", .commit_id[:12], .id, .user.login, {comment: .body}]'),
    ((f"{REST}/branches?per_page=100", "--paginate"), '.[] | ["ref", null, null, null, {branch: .name}]'),
    ((f"{REST}/tags?per_page=100", "--paginate"), '.[] | ["ref", null, null, null, {tag: .name}]'),
    # What REST gives only one pull request at a time: the text of a review, and the branch name, which stays on
    # the pull request after the branch is deleted.
    (("graphql", "--paginate", "-F", "owner={owner}", "-F", "name={repo}", "-f",
      "query=query($owner: String!, $name: String!, $endCursor: String) { repository(owner: $owner, name: $name) {"
      " pullRequests(first: 50, after: $endCursor) { pageInfo { hasNextPage endCursor } nodes { number headRefName"
      " reviews(first: 100) { pageInfo { hasNextPage } nodes { databaseId body author { login } } } } } } }"),
     '.data.repository.pullRequests.nodes[] | . as $pr | ["pull request", .number, null, null, '
     '{"branch name": .headRefName}], (.reviews.nodes[] | ["pull request", $pr.number, .databaseId, .author.login, '
     '{review: .body}]), (select(.reviews.pageInfo.hasNextPage) | ["more", .number, null, null, {}])'),
]


def check_github(report, run=tool):
    """Scan every text that the repository shows on GitHub, whoever wrote it. The author is an identity field."""
    texts, refs = 0, collections.Counter()
    for arguments, jq in HOSTED:
        out = run("gh", "api", *arguments, "--jq", f"{jq} | @json")
        if out is None:
            raise Unusable("gh failed, or is signed out: hosted texts not checked")
        for line in out.split("\n"):
            if not line.strip():
                continue
            try:
                kind, number, ident, author, fields = json.loads(line)
                fields = sorted(fields.items())
            except (ValueError, TypeError, AttributeError):
                raise Unusable("gh gave an answer of an unknown form: hosted texts not checked") from None
            if kind == "more":
                raise Unusable("a pull request has more reviews than one page: hosted texts not checked")
            where = kind if number is None else f"{kind} {'' if kind == 'commit' else '#'}{number}"
            where += "" if ident is None else f", id {ident}"
            if author:  # none when the account was deleted
                report.identity_field(f"{where}, author", author)
            for label, text in fields:
                if not text:
                    continue
                texts += 1
                if kind == "ref":
                    refs[label] += 1
                    report.ref(label, refs[label], text)
                else:  # a topic's label holds the topic itself
                    report.content(f"{where}, {'topic' if label.startswith('topic ') else label}", [text])
    return report.finish(f"{texts} texts", title="hosted texts")


def words(name):
    return [name, *(w.strip(".,;:()[]\"'") for w in name.split())]


def mail_parts(mail):
    local, _, host = mail.rpartition("@")
    return [mail, local, *host.split(".")]


def seed_sources(run):
    """(source, values) with None for a source this machine does not have. `run` is tool(), or a test's own."""
    # T3 Code signs its checkpoints, below refs/t3 or a copy such as refs/mac/t3, with its own name: no person's. Git's
    # `*` crosses `/`, so the second pattern also drops a branch called t3/x: what follows --all brings those back.
    log = run("git", "log", "--exclude=refs/t3/*", "--exclude=refs/*/t3/*", "--all", "--branches", "--tags", "--remotes",
              *(f"--glob=refs/*/{kind}/*" for kind in ("heads", "tags", "remotes")),
              "--format=%an%n%cn%x00%ae%n%ce%x00")
    if log is None:
        yield "git history", None
    else:
        fields = log.split("\0")
        names = {n for part in fields[0::2] for n in part.strip("\n").split("\n")}
        mails = {m for part in fields[1::2] for m in part.strip("\n").split("\n")}
        yield "git history", [v for n in sorted(names) for v in words(n)] + [v for m in sorted(mails)
                                                                            for v in mail_parts(m)]
    user = run("id", "-un")
    yield "system user", None if user is None else [user]
    yield "home folder", [os.path.basename(os.path.expanduser("~").rstrip("/\\"))]
    hosts = [run("scutil", "--get", key) for key in ("ComputerName", "LocalHostName", "HostName")] + [run("hostname")]
    hosts = [h.strip() for h in hosts if h]
    yield "machine names", [v for h in hosts for v in (h, h.split(".")[0])] or None
    parts = os.path.realpath(os.getcwd()).split(os.sep)
    yield "volume", [parts[2]] if parts[1:2] == ["Volumes"] and len(parts) > 2 else None
    try:
        account = json.loads(run("gh", "api", "user") or "")
        yield "GitHub account", [f"allow:{account['login']}", account["login"], *words(account.get("name") or "")]
    except (ValueError, KeyError, TypeError):
        yield "GitHub account", None
    try:
        net = json.loads(run(shutil.which("tailscale") or TAILSCALE_APP, "status", "--json") or "")
        tailnet = net.get("CurrentTailnet") or {}
        values = [tailnet.get("Name"), tailnet.get("MagicDNSSuffix"), net.get("MagicDNSSuffix")]
        values += [(v or "").split(".")[0] for v in values[1:]]
        for machine in [net.get("Self") or {}, *(net.get("Peer") or {}).values()]:
            dns = (machine.get("DNSName") or "").rstrip(".")
            values += [machine.get("HostName"), dns, dns.split(".")[0]]
        yield "tailnet", [v for v in values if v] or None
    except (ValueError, AttributeError, TypeError):
        yield "tailnet", None
    folder, uids, mails = os.path.dirname(list_path()), [], []
    try:
        for name in sorted(os.listdir(folder)):
            if name.endswith((".uid", ".email")):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    value = f.read().strip()
                if name.endswith(".uid"):
                    uids.append(value)
                else:
                    mails += [value, value.rpartition("@")[0]]
    except (OSError, UnicodeDecodeError):
        pass
    yield "game account ids", uids or None
    yield "game account mails", mails or None


def is_candidate(value):
    """True when `value` is too short or too common for the list; a person decides on it."""
    value = visible(value)
    return (len(value) < MIN_LITERAL or value.isdigit() and len(value) < MIN_NUMBER or not value.isprintable()
            or re.sub(r"[\s_-]+", " ", value.casefold()) in NOT_PERSONAL)


def in_source_tree(folder):
    while not os.path.isfile(os.path.join(folder, ".analysis-root")):
        if folder == os.path.dirname(folder):
            return False
        folder = os.path.dirname(folder)
    return True


def allow_value(place, reason, values, explicit=None):
    """Add the line `place` (PATH:LINE, of the working tree) to the allow file; prints counts only."""
    reason = " ".join(visible(reason or "").split())
    if not reason or not reason.isprintable():
        raise Unusable("--allow-value needs a --reason")
    if values is None:
        raise Unusable("no values file, so there is nothing to allow")
    given, _, line = place.rpartition(":")
    if not given or not re.fullmatch("[1-9][0-9]*", line):
        raise Unusable("--allow-value takes PATH:LINE")
    path = path_in(top_folder(), given).replace(os.sep, "/")
    if path.split("/")[0] == os.pardir:
        raise Unusable("the file is outside this repository")
    digests = {line_digest(path, text, int(line)) for text in texts_of(read_working(given))
               if any(at == int(line) for at, _ in scan_values(text, values))}
    if not digests:
        raise Unusable("no account value on that line")
    target = allow_path(explicit)
    if in_source_tree(os.path.realpath(os.path.dirname(target))):
        raise Unusable("the allow file would be inside a source tree: nothing written")
    known = load_allowed(explicit)
    append_private(target, [f"{d} {reason}" for d in sorted(digests - known)])
    print(f"allow file: {len(digests - known)} added, {len(digests | known)} lines")
    return 0


def append_private(path, lines):
    """Append to a file that only this user can read."""
    with os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600), "r+b") as f:
        os.chmod(path, 0o600)
        end = f.seek(0, os.SEEK_END)
        if end:
            f.seek(end - 1)
            if f.read(1) != b"\n" and lines:
                lines = ["", *lines]
        f.seek(0, os.SEEK_END)
        f.write("".join(f"{line}\n" for line in lines).encode("utf-8"))


def seed(extra=None, run=tool, seeds=None, shrink=False):
    """Append what this machine knows about its user to the local list; print counts only. A line moved by hand from
    the list to the candidates, or back, stays where it was put. `seeds`: the time of the account seeds when `extra` is
    their lines. The count that is remembered only grows, unless `shrink`: a list that lost lines is not made good by
    the few that a run finds again."""
    path = list_path()
    folder = os.path.realpath(os.path.dirname(path))
    if in_source_tree(folder):
        raise Unusable("the local list would be inside a source tree: nothing written")
    patterns, allow = load_list()
    candidates_path = os.path.join(folder, "personal.candidates")
    try:
        with open(candidates_path, encoding="utf-8") as f:
            candidates = {line.strip().casefold() for line in f}
    except FileNotFoundError:
        candidates = set()

    def known(value):
        plain = visible(value)
        return value.casefold() in candidates or any(
            p.rx.fullmatch(plain.casefold() if p.fold else plain) for p in patterns)

    sources = list(seed_sources(run))
    if extra is not None:
        sources.append(("given lines", extra))
    to_list, to_candidates, numbers = [], [], 0
    for source, values in sources:
        if values is None:
            print(f"seed: {source}: 0 (not available)")
            continue
        found = {" ".join(v.split()): None for v in values}  # in order, once each
        found.pop("", None)
        listed = held = 0
        for value in found:
            if value.startswith("#"):
                continue
            if value.startswith(("word:", "re:", "allow:")):
                try:
                    new_patterns, new_allow = parse_list(value.encode("utf-8"))
                except ListError:
                    if source != "given lines":  # a login too short for an allow: line
                        continue
                    raise Unusable("a given line is malformed: nothing written") from None
                if set(new_allow) <= set(allow) and {p.rx for p in new_patterns} <= {p.rx for p in patterns}:
                    continue
            elif known(value):
                continue
            elif is_candidate(value):
                candidates.add(value.casefold())
                to_candidates.append(value)
                numbers += value.isdigit()
                held += 1
                continue
            else:
                new_patterns, new_allow = parse_list(value.encode("utf-8"))
            patterns += new_patterns
            allow += new_allow
            to_list.append(value)
            listed += 1
        print(f"seed: {source}: {len(found)} found, {listed} added to the list, {held} to the candidates")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    append_private(path, to_list)
    append_private(candidates_path, to_candidates)
    count, seen = len(load_list()[0]), load_seen() or (0, 0)
    save_seen(count if shrink else max(count, seen[0]), seen[1] if seeds is None else seeds)
    print(f"seed: {len(to_list)} lines added to the list ({len(patterns)} patterns now), {len(to_candidates)} to the "
          f"candidates ({numbers} of them numbers too short to list)")
    return 0


def read_input(name):
    if name == "-":
        return sys.stdin.buffer.read()
    with open(name, "rb") as f:
        return f.read()


def run(args, local, allow, values, allowed_lines=frozenset(), account_data=False):
    if args.selftest:
        return selftest(local)
    with_notes = not (args.identity or args.github)
    try:
        notes = load_notes(args.notes) if with_notes or account_data else None
    except Unusable as e:
        print(e, file=sys.stderr)
        return 2
    if (with_notes and args.require_notes or account_data) and not (notes and notes.lines):
        print("no notes (--notes, GAMELAB_NOTES_DIR, or the notes folder beside the main checkout). "
              f"Run, with the folder that holds the notes: {SET_NOTES}", file=sys.stderr)
        return 3
    if not with_notes:
        notes = None
    if with_notes and args.notes and notes is None:
        print("--notes names no folder", file=sys.stderr)
        return 2
    report = Report(GENERIC + local, allow, values, notes, with_notes, allowed_lines)
    if args.text is None and args.message is None:
        try:
            if args.identity:
                return check_identity(report)
            if args.github:
                return check_github(report)
            if args.ci or args.all_refs or args.push or args.commits is not None:
                return run_history(args, report)
            return report.finish(f"{check_files(report, args.staged, args.paths)} files")
        except Unusable as e:
            print(e, file=sys.stderr)
            return 2
        except (OSError, subprocess.CalledProcessError) as e:  # git's own message could quote a name
            print(f"git failed ({type(e).__name__}): not a git checkout, no identity set, or a bad revision?",
                  file=sys.stderr)
            return 2
    try:
        data = read_input(args.text if args.message is None else args.message)
    except OSError as e:
        print(f"cannot read the text ({type(e).__name__})", file=sys.stderr)
        return 2
    report.data("text" if args.message is None else "message", data)
    return report.finish("1 texts")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0], allow_abbrev=False)
    parser.add_argument("paths", nargs="*", metavar="PATH")
    parser.add_argument("--staged", action="store_true", help="the files staged for commit")
    parser.add_argument("--text", metavar="FILE", help="one text; - is standard input")
    parser.add_argument("--message", metavar="FILE", help="a commit message")
    parser.add_argument("--identity", action="store_true", help="what the next commit would carry")
    parser.add_argument("--commits", nargs=argparse.REMAINDER, metavar="REV",
                        help="arguments for git rev-list; takes the rest of the line")
    parser.add_argument("--all-refs", action="store_true", help="every commit of every ref, and the ref names")
    parser.add_argument("--push", nargs=2, metavar=("NAME", "URL"), help="as a pre-push hook, ref lines on stdin")
    parser.add_argument("--ci", action="store_true", help="tracked files and the commits of the GitHub event")
    parser.add_argument("--github", action="store_true", help="the repository's texts on GitHub, through gh")
    parser.add_argument("--seed", action="store_true", help="collect this machine's strings into the local list")
    parser.add_argument("--seed-from", metavar="FILE", help="with --seed: more lines; - is standard input")
    parser.add_argument("--shrink", action="store_true", help="with --seed: the list was made smaller on purpose")
    parser.add_argument("--selftest", action="store_true", help="plant and detect every pattern")
    parser.add_argument("--values", metavar="FILE", help="the accounts' own numbers, one login per line")
    parser.add_argument("--allow-value", metavar="PATH:LINE", help="allow an account number that is there by chance")
    parser.add_argument("--reason", metavar="TEXT", help="with --allow-value: what the number is")
    parser.add_argument("--require-local", action="store_true",
                        help="exit 3 without a usable local list, a values file or a reply values file")
    parser.add_argument("--notes", metavar="DIR", help="the folder that holds the notes files")
    parser.add_argument("--require-notes", action="store_true", help="exit 3 without notes to compare with")
    args = parser.parse_args(argv)
    if args.commits is not None:
        # These two are ours, wherever they stand.
        args.require_local |= "--require-local" in args.commits
        args.require_notes |= "--require-notes" in args.commits
        args.commits = [a for a in args.commits if a not in ("--require-local", "--require-notes")]
        if not args.commits:
            parser.error("--commits needs a revision")
    if sum((bool(args.paths), args.staged, args.text is not None, args.message is not None, args.identity,
            args.commits is not None, args.all_refs, args.push is not None, args.ci, args.github, args.seed,
            args.selftest, args.allow_value is not None)) > 1:
        parser.error("choose one mode")
    if args.seed_from is not None and not args.seed:
        parser.error("--seed-from goes with --seed")
    if args.shrink and not args.seed:
        parser.error("--shrink goes with --seed")
    if args.reason is not None and args.allow_value is None:
        parser.error("--reason goes with --allow-value")
    sys.stdout.reconfigure(errors="backslashreplace")  # a path need not be valid UTF-8
    source = "personal list"
    try:
        if args.seed:
            extra, seeds = None, None
            if args.seed_from is not None:
                if os.path.realpath(args.seed_from) == os.path.realpath(seeds_path()):
                    seeds = os.stat(args.seed_from).st_mtime_ns  # before it is read: a newer one is then newer
                extra = read_input(args.seed_from).decode("utf-8").splitlines()
            return seed(extra, seeds=seeds, shrink=args.shrink)
        local, allow = load_list()
        source = "account values"
        values = load_values(args.values)
        source = "reply values"
        replies = load_reply_values()
        source = "allow file"
        allowed_lines = frozenset() if args.ci or values is None and replies is None else load_allowed(args.values)
    except ListError as e:
        print(f"{source}, {e}", file=sys.stderr)
        return 2
    except (Unusable, OSError, UnicodeDecodeError) as e:  # only --seed raises these here
        print(f"seed: {e if isinstance(e, Unusable) else type(e).__name__}", file=sys.stderr)
        return 2
    no_values = values is None or not values.logins  # a file without a login finds nothing
    values = with_replies(values, replies)
    if args.allow_value is not None:
        try:
            return allow_value(args.allow_value, args.reason, values, args.values)
        except Unusable as e:
            print(e, file=sys.stderr)
        except (OSError, subprocess.CalledProcessError) as e:
            print(f"cannot read the file, or not a git checkout ({type(e).__name__})", file=sys.stderr)
        return 2
    if not (args.ci or args.selftest) and misled():
        print("GAMELAB_WORK_DIR names a folder without account data, but the default work folder holds some, so the check "
              "would compare with nothing. Run: unset GAMELAB_WORK_DIR", file=sys.stderr)
        return 3
    account_data = not (args.ci or args.selftest) and data_machine()
    if account_data:
        try:
            blind = nothing_to_compare(local, no_values, replies, args.values)
        except OSError as e:
            blind = f"the files to compare with cannot be read ({type(e).__name__}). Run: {SEED_VALUES}"
        if blind:
            print(f"this machine holds account data, so the check needs its files: {blind}", file=sys.stderr)
            return 3
    if args.require_local and not local:
        print("no usable local list (GAMELAB_PERSONAL_LIST, or keys/personal.list in the work folder). "
              f"Run: {SEED_LIST}", file=sys.stderr)
        return 3
    if args.require_local and no_values:
        print("no values file with a login in it (GAMELAB_ACCOUNT_VALUES, or keys/account-values.txt in the work folder)",
              file=sys.stderr)
        return 3
    if args.require_local and not replies:
        print("no reply values file with a number in it (GAMELAB_REPLY_VALUES, or keys/reply-values.txt in the work "
              f"folder). Run: {SEED_VALUES}", file=sys.stderr)
        return 3
    code = run(args, local, allow, values, allowed_lines, account_data)
    if not local:
        print("local list: none")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
