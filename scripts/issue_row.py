"""Read and update one row of the coordination issue without reading its 39,000-character body (ENV-4).

Why: every claim or status update meant fetching the whole issue body, editing one table row by hand and writing it
back, about 10,000 tokens each (MEASURED 2026-12-19: the body is 39,156 characters). These commands do the row
edit on the text and print one line. The row functions (`find_row`, `set_cell`, `add_row`, `next_id`) are pure.

    .venv/bin/python scripts/issue_row.py show ID                  # the row, one line
    .venv/bin/python scripts/issue_row.py next PREFIX              # the next free ID (table, pull request titles, claiming: comments)
    .venv/bin/python scripts/issue_row.py set ID STATUS [--dry-run]
    .venv/bin/python scripts/issue_row.py claim ID TITLE [--mine] [--dry-run]   # add or take the row, post `claiming: ID`
    .venv/bin/python scripts/issue_row.py done ID PR [--comment-only] [--dry-run]   # `done: ID -> public PR n`, mark the row
    .venv/bin/python scripts/issue_row.py comment FILE                 # post FILE as a comment

The issue is in the private repository, whose checkout is the notes folder (`gamelab.paths.notes_dir`, ENV-7): every
issue command of `gh` runs there. PR is a pull request of this, the public repository, so it is written without `#`,
which would link to a number of the private one. `next` reads the pull request titles of both.

Status cells hold results and maintainer decisions, so `claim` and `done` never overwrite one: they put a short
prefix before the old text (`claiming; ...`, `done (public PR n); ...`) and are idempotent. `set` replaces
the cell on purpose.
All sessions share one GitHub login, so a claim is refused on evidence, not on the login: the row shows a claimer and
a status that is not done, or a `claiming: ID` comment has no later `done: ID` or `handoff` comment. `--mine` says
the claim is yours. An unclaimed row gets the claimer filled in: always the role `agent`, never an account (the author
of the `claiming:` comment shows that); a cell that holds text is left as it is. The
add-or-set choice and the claim check run on the body being written, and the body is read back afterwards: if our own line is missing the command fails (exit 4); if
other lines changed meanwhile it prints a warning and goes on (the comment is still posted). A write by another
session in the moment before ours can still be overwritten: the `updatedAt` check narrows that gap, it cannot close it.

In a public repository anyone can open an issue or a pull request and comment, and sessions act on what this prints
(ENV-7). So only the text of the owner, members and collaborators counts (INSIDE): an issue of the same title, a
comment or a pull request title of anyone else is ignored, and their number goes to standard error; an issue given by
`--issue` is refused when an outsider opened it. When the issue's repository is public, or cannot be asked, everything
this posts goes through `scripts/check_personal.py --text` first; for a private one it says that it did not check. Of
an issue body only what we add is checked: the cells that differ in a changed row, and every other added line whole. The rest is on GitHub already, and an old hit must not
block every later update (`check_personal.py --github` reads the whole body). Without a local list the check has its
generic patterns only: the command goes on and says so on standard error.

Exit codes: 0 ok; 1 ID absent or in two rows, two coordination issues, or an `--issue` from outside; 2 bad use (`|`
in a status, a control character or newline in a cell), or the personal check found something or could not run (nothing
posted), or no notes folder, or gh cannot reach the repository from there;
3 a live claim by someone else (stop and tell the user); 4 the issue changed twice while writing, or our own line
is missing on read-back; 5 `gh` missing, signed out or failing. A write re-reads `updatedAt` just before
`gh issue edit --body-file` and retries once. `--dry-run` runs the same check as a write, prints only the changed row
and writes nothing. Cells split on `|` not escaped as `\\|`; CRLF line ends are kept.
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from gamelab import paths  # noqa: E402
from notes import clean_env  # noqa: E402

NO_NOTES = "coordination: not available (no notes checkout)"
ISSUE_TITLE = "Coordinating who works on what"
CELL_SPLIT = re.compile(r"(?<!\\)\|")
CLAIMER = "agent"
INSIDE = {"OWNER", "MEMBER", "COLLABORATOR"}
CHECK = Path(__file__).resolve().parent / "check_personal.py"
_outside = {}  # what the running command left out, by kind; main() prints it
_notes = set()  # other lines for standard error at the end of the command
_private = {}  # {"issue": whether the issue's repository is private}, once it was asked


class Stop(Exception):
    """An error with the exit code to leave with."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class GhFailed(Stop):
    """gh ran, is signed in and failed."""


def run_gh(folder, args, input=None, env=None):
    """Run gh for the repository of the checkout `folder` and return its stdout; exit code 5 when it is missing, signed
    out or fails. GH_REPO would name one repository for both checkouts, so it does not count here; `env` adds
    variables for this one call."""
    env = {**{k: v for k, v in clean_env().items() if k != "GH_REPO"}, **(env or {})}
    try:
        p = subprocess.run(["gh", *args], cwd=folder, env=env, capture_output=True, text=True, input=input)
    except FileNotFoundError:
        raise Stop(5, "gh is not installed") from None
    if p.returncode:
        signed_out = p.returncode == 4 or "gh auth login" in p.stderr
        raise (Stop if signed_out else GhFailed)(5, f"gh {' '.join(args[:2])} failed: {p.stderr.strip()[:200]}")
    return p.stdout


def issue_folder():
    """The checkout of the repository that holds the issue; Stop(2) without one."""
    try:
        folder = paths.notes_dir()
    except paths.InsideRepoError as e:
        raise Stop(2, str(e)) from None
    if folder is None:
        raise Stop(2, NO_NOTES)
    return folder


def gh(*args, input=None):
    """gh for the issue's repository."""
    return run_gh(issue_folder(), args, input)


def code_gh(*args):
    """gh for this repository, which holds the code and its pull requests."""
    return run_gh(ROOT, args)


# ---- pure functions on the body text ------------------------------------------------------------------------

def _split(line):
    """(eol, cells) of a table row line; cells keep their spacing, the empty ends outside the bars are dropped."""
    eol = line[len(line.rstrip("\r\n")):]
    parts = CELL_SPLIT.split(line.rstrip("\r\n").strip())
    return eol, parts[1:-1]


def _is_row(line):
    return line.lstrip().startswith("|") and line.rstrip().endswith("|")


def check_text(text, escape_pipe=False):
    """`text` safe for a cell: a control character or newline is refused (exit 2); an unescaped `|` is refused, or
    escaped as `\\|` with `escape_pipe`."""
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise Stop(2, "a cell must not hold a newline or a control character")
    if CELL_SPLIT.search(text):
        if not escape_pipe:
            raise Stop(2, "a status must not hold `|` (write `\\|`)")
        text = CELL_SPLIT.sub(lambda m: "\\|", text)
    return text


def find_row(body, row_id):
    """Indexes (into `body.splitlines(keepends=True)`) of the table rows whose first cell is `row_id`."""
    hits = []
    for i, line in enumerate(body.splitlines(keepends=True)):
        if _is_row(line):
            cells = _split(line)[1]
            if cells and cells[0].strip() == row_id:
                hits.append(i)
    return hits


def _one(body, row_id):
    hits = find_row(body, row_id)
    if not hits:
        raise Stop(1, f"{row_id}: no such row")
    if len(hits) > 1:
        raise Stop(1, f"{row_id}: in {len(hits)} rows (lines {', '.join(str(h + 1) for h in hits)})")
    return hits[0]


def _join(cells, eol):
    return "|" + "|".join(cells) + "|" + eol


def change_row(body, row_id, fn):
    """`body` with the cells of row `row_id` replaced by `fn(cells)` (a new list); returns (new body, row line)."""
    i = _one(body, row_id)
    lines = body.splitlines(keepends=True)
    eol, cells = _split(lines[i])
    lines[i] = _join(fn(list(cells)), eol)
    return "".join(lines), lines[i].rstrip("\r\n")


def set_cell(body, row_id, status):
    """`body` with the Status (last) cell of the row `row_id` replaced; returns (new body, changed row line)."""
    status = check_text(status)

    def fn(cells):
        cells[-1] = f" {status} "
        return cells
    return change_row(body, row_id, fn)


def claimed_status(old):
    """The status after a claim: `claiming; ` before the old text, once."""
    old = old.strip()
    if re.match(r"claiming\b", old, re.I):
        return old
    return f"claiming; {old}" if old else "claiming"


def done_status(old, pr):
    """The status after `done` for pull request `pr`: `done (public PR n); ` before the old text, once per
    PR. An older `done (#n)` is a pull request of the private repository."""
    old = old.strip()
    old = re.sub(r"^claiming\b;?\s*", "", old, flags=re.I)
    chain = re.match(r"^((?:done \((?:#|public PR )\d+\);? ?)*)", old).group(1)
    if f"(public PR {pr})" in chain:
        return old
    return f"done (public PR {pr}); {old}" if old else f"done (public PR {pr})"


def claim_row(body, row_id, claimer):
    """`body` with row `row_id` claimed: the claimer filled in when empty, the status prefixed."""
    def fn(cells):
        if not cells[-2].strip():
            cells[-2] = f" {check_text(claimer)} "
        cells[-1] = f" {claimed_status(cells[-1])} "
        return cells
    return change_row(body, row_id, fn)


def done_row(body, row_id, pr):
    def fn(cells):
        cells[-1] = f" {done_status(cells[-1], pr)} "
        return cells
    return change_row(body, row_id, fn)


def add_row(body, row_id, title, claimer, status="claiming"):
    """`body` with a new row after the last row of the same prefix (else after the last ID row)."""
    row_id, title, claimer = check_text(row_id), check_text(title, True), check_text(claimer, True)
    prefix = row_id.rsplit("-", 1)[0]
    lines = body.splitlines(keepends=True)
    same, anyid = None, None
    for i, line in enumerate(lines):
        if _is_row(line):
            first = _split(line)[1][0].strip() if _split(line)[1] else ""
            if re.fullmatch(r"[A-Z]+-\d+", first):
                anyid = i
                if first.startswith(prefix + "-"):
                    same = i
    at = same if same is not None else anyid
    if at is None:
        raise Stop(1, "no ID table in the body")
    eol, cells = _split(lines[at])
    new = [" "] * len(cells)
    new[0], new[1] = f" {row_id} ", f" {title} "
    new[-2], new[-1] = f" {claimer} ", f" {status} "
    if not eol:  # the table ends the body without a newline: end that line, and keep the body's own ending
        eol = "\r\n" if "\r\n" in body else "\n"
        lines[at] += eol
        lines.insert(at + 1, _join(new, ""))
    else:
        lines.insert(at + 1, _join(new, eol))
    return "".join(lines), lines[at + 1].rstrip("\r\n")


def next_id(prefix, body, titles=(), comments=()):
    """`PREFIX-n` with n one above every n seen in the table, the pull request titles and the comments."""
    rx = re.compile(rf"(?<![A-Z]){re.escape(prefix)}-(\d+)")
    seen = [int(m) for line in body.splitlines() if _is_row(line) and _split(line)[1]
            for m in rx.findall(_split(line)[1][0])]
    for text in list(titles) + list(comments):
        seen += [int(m) for m in rx.findall(text)]
    return f"{prefix}-{max(seen, default=0) + 1}"


ID_TOKEN = re.compile(r"(?<![\w-])[A-Z]+-\d+(?!\w)")


def action_ids(line, action):
    """The IDs named on a `action: ID[, ID...]` line (whole IDs only: ENV-12 is not ENV-1), else None."""
    m = re.match(rf"\s*{action}:(.*)", line, re.I)
    return ID_TOKEN.findall(m.group(1)) if m else None


def live_claims(body, comments, row_id):
    """What shows that `row_id` is claimed now: the row (a claimer and a status that is not done), and a
    `claiming: ID` comment with no later `done: ID` or handoff comment. Returns a list of sentences."""
    found = []
    for i in find_row(body, row_id)[:1]:
        cells = _split(body.splitlines(keepends=True)[i])[1]
        claimer, status = cells[-2].strip(), cells[-1].strip()
        if claimer and not status.lower().startswith(("done", "answered")):
            found.append(f"row {row_id}: claimed by {claimer}, status '{status[:80]}'")
    eid = re.escape(row_id)
    whole = re.compile(rf"(?<![\w-]){eid}(?!\w)")
    live = None
    for c in comments:
        text = c["body"]
        who = (c.get("author") or {}).get("login", "?")
        when = c.get("createdAt", "")[:16]
        for line in text.splitlines():
            if row_id in (action_ids(line, "claiming") or []):
                live = f"comment of {when} by {who}: '{line.strip()[:80]}'"
            elif row_id in (action_ids(line, "done") or []):
                live = None
        if whole.search(text) and re.search(r"hand-?off", text, re.I):
            live = None
    if live:
        found.append(live)
    return found


def has_action(comments, action, row_id, pr=None):
    """Whether a comment already holds `action: ID` (and `public PR n` for done): matched by ID and
    action, not the whole line."""
    for c in comments:
        for line in c["body"].splitlines():
            if row_id in (action_ids(line, action) or []) and (
                    pr is None or re.search(rf"\bpublic PR {re.escape(str(pr))}(?!\d)", line)):
                return True
    return False


def verify_readback(old, new, read):
    """Fail (Stop 4) when a line we wrote is missing from the body read back. Returns the number of other lines of
    the body we started from that are gone (another session changed the issue meanwhile): the caller warns."""
    norm = lambda t: t.replace("\r\n", "\n").splitlines()  # noqa: E731
    old_l, new_l, read_l = norm(old), norm(new), set(norm(read))
    ours = [l for l in new_l if l not in set(old_l)]
    gone_ours = [l for l in ours if l not in read_l]
    replaced = {l for l in old_l if l not in set(new_l)}
    lost = [l for l in old_l if l not in replaced and l not in read_l]
    if gone_ours:
        raise Stop(4, f"read-back check failed: {len(gone_ours)} of our lines are missing from the issue body; "
                      f"check the issue before writing again")
    return len(lost)


# ---- whose text counts, and what may be posted ---------------------------------------------------------------

def inside(items):
    """(kept, number left out): the items written by the owner, a member or a collaborator. One without an
    association is left out."""
    kept = [i for i in items if (i.get("authorAssociation") or i.get("author_association")) in INSIDE]
    return kept, len(items) - len(kept)


def outside_line(counts):
    """`3 comments and 1 pull request from outside, not shown`; empty when nothing was left out."""
    parts = [f"{n} {kind}{'' if n == 1 else 's'}" for kind, n in counts.items() if n]
    return " and ".join(parts) + " from outside, not shown" if parts else ""


def added_text(old, new):
    """What `new` adds to `old`: of a changed table row the cells that differ, of any other added line all of it. A
    row counts as changed when its ID is in one row of `old` and both have the same number of cells."""
    lines, added = old.splitlines(), []
    for line in new.splitlines():
        if line in lines:
            continue
        cells = _split(line)[1] if _is_row(line) else []
        rows = find_row(old, cells[0].strip()) if cells else []
        before = _split(lines[rows[0]])[1] if len(rows) == 1 else []
        added += [c for c, b in zip(cells, before) if c != b] if len(cells) == len(before) > 0 else [line]
    return "\n".join(added)


def personal_check(text):
    """Stop(2) unless scripts/check_personal.py ran on `text` and found nothing. Its output never holds the match."""
    with tempfile.TemporaryDirectory() as d:
        path = Path(d, "text.md")
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        p = subprocess.run([sys.executable, "-I", str(CHECK), "--text", str(path)], capture_output=True, text=True)
    if p.returncode:
        why = "found something" if p.returncode == 1 else f"could not run (exit {p.returncode})"
        raise Stop(2, f"{(p.stdout + p.stderr).strip()}\nthe personal check {why}: nothing posted")
    if "local list: none" in p.stdout.splitlines():
        _notes.add("personal check: generic patterns only (no local list)")


def check_post(text):
    """The personal check of what is about to be posted, unless GitHub says that the issue's repository is private."""
    if "issue" not in _private:
        try:
            _private["issue"] = json.loads(gh("repo", "view", "--json", "visibility"))["visibility"] == "PRIVATE"
        except (Stop, ValueError, KeyError, TypeError):
            _private["issue"] = False
    if _private["issue"]:
        _notes.add("issue text: private repository, not checked")
    else:
        personal_check(text)


# ---- gh side ------------------------------------------------------------------------------------------------

def api_items(gh, path, jq):
    """The objects that `jq` prints for every page of a list of this repository. `gh issue list` and `gh pr list`
    cannot tell the author's association; the REST lists can."""
    out = gh("api", "--paginate", f"repos/{{owner}}/{{repo}}/{path}", "--jq", jq)
    return [json.loads(line) for line in out.split("\n") if line.strip()]  # a title may hold other line separators


def coordination_issues(gh):
    """(numbers of the open issues with the coordination title that count, how many others have that title)"""
    found = api_items(gh, "issues?state=open&per_page=100",
                      ".[] | select(.pull_request | not) | {number, title, author_association}")
    kept, left_out = inside([i for i in found if i["title"] == ISSUE_TITLE])
    return [str(i["number"]) for i in kept], left_out


def pull_requests(gh, state):
    """(the pull requests that count, newest first, how many others)"""
    return inside(api_items(gh, f"pulls?state={state}&per_page=100",
                            ".[] | {number, title, headRefName: .head.ref, author_association}"))


def issue_number():
    numbers, _outside["issue"] = coordination_issues(gh)
    if not numbers:
        raise Stop(5, "coordination issue not found (cannot read claims)")
    if len(numbers) > 1:
        raise Stop(1, f"{len(numbers)} open issues are titled '{ISSUE_TITLE}' (#{', #'.join(numbers)}): "
                      f"close one or give --issue")
    return numbers[0]


def given_issue(number):
    """The issue of `--issue`, when someone inside opened it."""
    if not re.fullmatch(r"#?\d+", number):
        raise Stop(2, f"--issue takes an issue number, not {number!r}")
    number = number.lstrip("#")
    by = gh("api", f"repos/{{owner}}/{{repo}}/issues/{number}", "--jq", ".author_association").strip()
    if by not in INSIDE:
        raise Stop(1, f"#{number} was opened from outside (not by the owner, a member or a collaborator): not read")
    return number


def fetch(num, fields="body,comments,updatedAt"):
    data = json.loads(gh("issue", "view", num, "--json", fields))
    if "comments" in data:
        data["comments"], _outside["comment"] = inside(data["comments"])
    return data


def checked(data, transform, comment=""):
    """(new body, row) of `transform(data)` after the personal check of what it adds and of `comment`, which the
    caller posts next."""
    new, row = transform(data)
    check_post(added_text(data["body"], new) + "\n" + comment)
    return new, row


def write_body(num, transform, comment=""):
    """Apply `transform(data) -> (new body, row)` to the body being written; write unless the issue changed meanwhile
    (one retry, else 4); read the body back and fail if our change or a row of another session is missing.
    The personal check (`checked`) runs before anything is written."""
    for _ in range(2):
        data = fetch(num)
        new, row = checked(data, transform, comment)
        if fetch(num, "updatedAt")["updatedAt"] == data["updatedAt"]:
            with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8", newline="", delete=False) as f:
                f.write(new)
            try:
                gh("issue", "edit", num, "--body-file", f.name)
            finally:
                Path(f.name).unlink(missing_ok=True)
            lost = verify_readback(data["body"], new, fetch(num, "body")["body"])
            if lost:
                print(f"warning: {lost} other lines of the issue body changed while we wrote (another session?); "
                      f"our line is in", file=sys.stderr)
            return row
    raise Stop(4, "the issue changed twice while writing; nothing written")


def run(args):
    try:
        num = issue_number() if args.issue is None else given_issue(args.issue)
    except GhFailed as e:
        raise Stop(2, f"gh cannot read the issue from the notes checkout {issue_folder()}: {e}") from None
    cmd = args.cmd
    if cmd == "show":
        body = fetch(num, "body")["body"]
        i = _one(body, args.id)
        row = body.splitlines()[i].strip()
        print(row if len(row) <= 300 else row[:297] + "...")
        return 0
    if cmd == "next":
        data = fetch(num)
        prs, there = pull_requests(gh, "all")
        ours, here = pull_requests(code_gh, "all")
        _outside["pull request"] = there + here
        print(next_id(args.prefix, data["body"], [p["title"] for p in prs + ours],
                      [c["body"] for c in data["comments"]]))
        return 0
    if cmd == "comment":
        try:
            text = sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()
        except OSError as e:
            raise Stop(2, f"cannot read {args.file}: {type(e).__name__}") from None
        check_post(text)
        with tempfile.TemporaryDirectory() as d:  # what was checked is what is posted
            Path(d, "comment.md").write_bytes(text)
            gh("issue", "comment", num, "--body-file", str(Path(d, "comment.md")))
        print(f"commented on #{num}")
        return 0
    if cmd == "set":
        transform = lambda d: set_cell(d["body"], args.id, args.status)  # noqa: E731
        print(checked(fetch(num), transform)[1] if args.dry_run else write_body(num, transform))
        return 0
    if cmd == "claim":
        def transform(d):
            if find_row(d["body"], args.id):
                _one(d["body"], args.id)  # in two rows: exit 1 before any claim check
            live = live_claims(d["body"], d["comments"], args.id)
            if live and not args.mine:
                raise Stop(3, f"{args.id} has a live claim: " + "; ".join(live)
                              + ". Stop and tell the user (--mine if the claim is yours)")
            if find_row(d["body"], args.id):
                return claim_row(d["body"], args.id, CLAIMER)
            if not args.title:
                raise Stop(2, f"{args.id} has no row: give a TITLE to add one")
            return add_row(d["body"], args.id, args.title, CLAIMER)
        data = fetch(num)
        line = f"claiming: {args.id}"
        if args.dry_run:
            print(checked(data, transform, line)[1])
            return 0
        print(write_body(num, transform, line))
        if not has_action(data["comments"], "claiming", args.id):
            gh("issue", "comment", num, "--body", line)
        return 0
    if cmd == "done":
        if not re.fullmatch(r"#?\d+", args.pr):
            raise Stop(2, f"done takes a pull request number, not {args.pr!r}")
        pr = args.pr.lstrip("#")
        data = fetch(num)
        line = f"done: {args.id} -> public PR {pr}"
        if args.comment_only:
            if not has_action(data["comments"], "done", args.id, pr):
                check_post(line)
                if not args.dry_run:
                    gh("issue", "comment", num, "--body", line)
            print(line)
            return 0
        transform = lambda d: done_row(d["body"], args.id, pr)  # noqa: E731
        if args.dry_run:
            print(checked(data, transform, line)[1])
            return 0
        print(write_body(num, transform, line))
        if not has_action(data["comments"], "done", args.id, pr):
            gh("issue", "comment", num, "--body", line)
        return 0
    return 2


def parser():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--issue", help="issue number (default: found by title)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show").add_argument("id")
    sub.add_parser("next").add_argument("prefix")
    p = sub.add_parser("set")
    p.add_argument("id"), p.add_argument("status"), p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("claim")
    p.add_argument("id"), p.add_argument("title", nargs="?", default=""), p.add_argument("--dry-run", action="store_true")
    p.add_argument("--mine", action="store_true", help="the live claim found is yours")
    p = sub.add_parser("done")
    p.add_argument("id"), p.add_argument("pr"), p.add_argument("--dry-run", action="store_true")
    p.add_argument("--comment-only", action="store_true", help="post the done line only; leave the row alone")
    sub.add_parser("comment").add_argument("file")
    return ap


def main(argv=None):
    args = parser().parse_args(argv)
    _outside.clear()
    _notes.clear()
    _private.clear()
    try:
        return run(args)
    except Stop as e:
        print(str(e), file=sys.stderr)
        return e.code
    finally:
        if outside_line(_outside):
            print(outside_line(_outside), file=sys.stderr)
        for note in sorted(_notes):
            print(note, file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
