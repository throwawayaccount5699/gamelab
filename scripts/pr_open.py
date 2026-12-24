"""Open, edit or comment on a pull request of this repository, after the personal check of its text (ENV-7).

Why: this repository is public and holds no results. A plan or a report is full of measurements, and a pull request's
text is the widest way from the private notes to the public: no commit hook reads it, and GitHub keeps every edit. So
the title and the body go through `scripts/check_personal.py --text` first, which also compares them with the lines of
the notes folder when there is one. `gh` gets the very bytes that were checked.

    .venv/bin/python scripts/pr_open.py open --title TITLE --body-file FILE [--draft]
    .venv/bin/python scripts/pr_open.py comment N FILE
    .venv/bin/python scripts/pr_open.py edit N --body-file FILE

FILE is UTF-8; `-` is standard input. The branch must be pushed before `open`. Without the local list, the accounts'
values or the notes folder, as for an outside contributor, the rest is checked and one line says what was missing. On a
machine that holds account data nothing is posted then: the check's own line names the cure.

Exit codes: 0 posted; 1 the check found something: each place is printed, never its text; 2 bad use (an empty title or
body, a file that cannot be read) or a check that could not run; 3 the check had nothing to compare with; 5 gh missing,
signed out, failing, or with a credential that is not the one named in WORK/keys/publish.login (scripts/publisher.py).
Only 0 posts.
"""
import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import issue_row  # noqa: E402
import publisher  # noqa: E402
from issue_row import Stop  # noqa: E402

CHECK = Path(__file__).resolve().parent / "check_personal.py"
gh = issue_row.code_gh


def read_body(name, what="the body"):
    """The bytes of a text; Stop when they cannot be read, are not UTF-8 or hold only white space."""
    try:
        data = sys.stdin.buffer.read() if name == "-" else Path(name).read_bytes()
        text = data.decode("utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise Stop(2, f"cannot read {what} ({type(e).__name__}): nothing posted") from None
    if not text.strip():
        raise Stop(2, f"{what} is empty: nothing posted")
    return data


def check(label, path, *flags):
    """Run the personal check on one text. Returns (its exit code, what it had nothing to compare with)."""
    p = subprocess.run([sys.executable, "-I", str(CHECK), "--text", str(path), *flags], capture_output=True, text=True)
    if p.returncode:
        said = (p.stdout + p.stderr).strip()  # `text:3: kind [id]`: the place, never the match
        print(re.sub(r"^text(?=[:,])", label, said, flags=re.M), file=sys.stderr)
    lines = p.stdout.splitlines()
    missing = [what for what, absent in (("no local list", "local list: none" in lines),
                                         ("no account values", "\naccount values: " not in p.stdout),
                                         ("no notes", "notes: not available" in lines)) if absent]
    return p.returncode, missing


def check_texts(folder, texts, *flags):
    """Write every (label, bytes) of `texts` to `folder` and check it; the files, or Stop when one does not pass."""
    files, codes, missing = [], [], []
    for label, data in texts:
        files.append(Path(folder, f"{label}.md"))
        files[-1].write_bytes(data)
        code, missing = check(label, files[-1], *flags)
        if code == 3:
            raise Stop(3, "the check could not compare: nothing posted")
        codes.append(code)
    if any(code not in (0, 1) for code in codes):
        raise Stop(2, "the personal check could not run: nothing posted")
    if any(codes):
        raise Stop(1, "the personal check found something: nothing posted")
    if missing:
        how = "generic patterns only" if missing[0] == "no local list" else "not everything was compared"
        print(f"personal check: {how} ({', '.join(missing)})", file=sys.stderr)
    return files


def post(texts, command):
    """Check every (label, bytes) of `texts`, then run gh with `command(paths of the texts)`."""
    with tempfile.TemporaryDirectory() as d:
        files = check_texts(d, texts)
        try:
            publisher.check_gh()
        except Stop as e:
            raise Stop(e.code, f"{e}: nothing posted") from None
        print(gh(*command(files)).strip())
    return 0


def number(text):
    if not re.fullmatch(r"#?[0-9]+", text):
        raise argparse.ArgumentTypeError("not a pull request number")
    return text.lstrip("#")


def title(text):
    if not text.strip() or not text.isprintable():
        raise argparse.ArgumentTypeError("empty, or more than one line")
    return text


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("open", help="open a pull request from the current branch")
    p.add_argument("--title", type=title, required=True)
    p.add_argument("--body-file", metavar="FILE", required=True)
    p.add_argument("--draft", action="store_true")
    p = sub.add_parser("comment", help="comment on a pull request")
    p.add_argument("number", type=number, metavar="N")
    p.add_argument("body_file", metavar="FILE")
    p = sub.add_parser("edit", help="replace a pull request's body")
    p.add_argument("number", type=number, metavar="N")
    p.add_argument("--body-file", metavar="FILE", required=True)
    a = ap.parse_args(argv)
    try:
        body = ("body", read_body(a.body_file))
        if a.cmd == "open":
            return post([("title", a.title.encode("utf-8")), body],
                        lambda f: ["pr", "create", "--title", a.title, "--body-file", str(f[1]),
                                   *(["--draft"] if a.draft else [])])
        return post([body], lambda f: ["pr", a.cmd, a.number, "--body-file", str(f[0])])
    except Stop as e:
        print(e, file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
