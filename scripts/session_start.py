"""Print what a session needs at start in one short screen.

Why: every session ran the same half-dozen commands by hand (uv sync, the task queue, open pull requests, the journal).
This prints the size of the queue, the claimed items, the open pull requests and the newest journal headings, so the
agent's context starts small.

The queue and the journal are in the private notes checkout (`gamelab.paths.notes_dir`), the pull requests in
this repository. Without that checkout, as on an outside contributor's machine, one line says so and the rest is
printed. When the files that let the personal check find the accounts' own values are missing or older than the newest
capture, it writes them again (`tools.accounts seeds`, then the local list) and `account seeds: refreshed` gives their
number; when that fails the line says what to run. It is silent where there are no captures.

Only pull requests of the owner, members and collaborators are printed, the rest as a count:
sessions act on this text, and in a public repository anyone can write some (`scripts/github.py`). The
`privacy:` line says whether the hooks are installed, whether commits here carry the noreply address, how many
patterns the local list has, how many lines the allow file lets pass, what
`scripts/check_personal.py --github` found in the hosted texts (patterns, and the accounts' own values), and until which
day the repository's interaction limit holds, which GitHub ends after six months at most: with fewer than 30 days left
it is renewed. A part that could not be read says `not checked`; nothing personal is
printed.

    .venv/bin/python scripts/session_start.py [--no-sync]

Needs `gh` signed in. It writes three things only: what `uv sync` does to `.venv/`, the seed files in WORK/keys, and the
renewed interaction limit on GitHub.
"""
import argparse
import collections
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_personal  # noqa: E402
import github  # noqa: E402
import notes  # noqa: E402
import queue_row  # noqa: E402
from gamelab import paths  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "scripts" / "check_personal.py"
NOREPLY = "@users.noreply.github.com"
SEEDS_HINT = f"({check_personal.SEED_VALUES})"
RENEW_DAYS = 30


def run(*cmd, check=False):
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if check and p.returncode:
        sys.exit(f"{' '.join(cmd)} failed: {p.stderr.strip()}")
    return p.stdout.strip()


def gh(*args):
    """The output of gh in this repository; github.Stop when it is missing, signed out or fails."""
    return github.code_gh(*args)


def personal(*args):
    """(exit code, output) of the personal check; exit None when it did not end."""
    try:
        p = subprocess.run([sys.executable, "-I", str(CHECK), *args], cwd=ROOT, capture_output=True, text=True,
                           timeout=180)
    except subprocess.TimeoutExpired:
        return None, ""
    return p.returncode, p.stdout


def hooks_state():
    """The setting may name the folder from the checkout, or by its full path here or in the main checkout: git runs the
    hooks in each case."""
    value = run("git", "config", "core.hooksPath")
    folder = (ROOT / value).resolve()
    known = {(top / ".githooks").resolve() for top in (ROOT, paths.main_checkout(ROOT))}
    if value and folder in known and os.access(folder / "pre-commit", os.X_OK):
        return "hooks ok"
    return "hooks NOT installed (sh scripts/install_hooks.sh)"


def identity_state():
    idents = [run("git", "var", f"GIT_{who}_IDENT") for who in ("AUTHOR", "COMMITTER")]
    if all(re.search(rf"{re.escape(NOREPLY)}>", i) for i in idents):
        return "identity noreply"
    return "identity NOT noreply"


def list_state():
    code, out = personal("--selftest")
    m = re.search(r"^selftest: (\d+) of (\d+) local ", out, re.M)
    if code not in (0, 1) or not m:
        return "list not checked"
    if m[2] == "0":
        return "list none"
    return f"list {m[2]} patterns" + ("" if m[1] == m[2] else f" (only {m[1]} detected)")


def allowed_state():
    try:
        return f"allowed lines {len(check_personal.load_allowed())}"
    except check_personal.ListError:
        return "allowed lines not checked"


def hosted_state():
    code, out = personal("--github")
    m = re.search(r"^hosted texts: (\d+) of (\d+) patterns found in (\d+) texts", out, re.M)
    v = re.search(r"^account values: (\d+) of (\d+) values found in ", out, re.M)  # absent without a values file
    values = int(v[1]) if v else 0
    if not m or code != (1 if int(m[1]) or values else 0):
        return "hosted texts not checked"
    return (f"hosted texts {m[1]} of {m[2]}" + (f" and {values} account values" if values else "")
            + (" (run scripts/check_personal.py --github)" if code else ""))


def limit_state():
    """The interaction limit keeps outsiders from writing; GitHub ends it by itself after at most six months."""
    try:
        visibility = gh("api", "repos/{owner}/{repo}", "--jq", ".visibility").strip()
        if visibility != "public":
            return visibility or "interaction limit not checked"
        limit = json.loads(gh("api", "repos/{owner}/{repo}/interaction-limits").strip() or "{}")
        if not limit.get("expires_at"):
            return "NO interaction limit"
        left = datetime.datetime.fromisoformat(limit["expires_at"]) - datetime.datetime.now(datetime.timezone.utc)
    except (github.Stop, ValueError, TypeError):  # TypeError: a time without a zone
        return "interaction limit not checked"
    state = f"interaction limit {limit.get('limit')} until {limit['expires_at'][:10]}"
    if left >= datetime.timedelta(days=RENEW_DAYS):
        return state
    try:
        new = json.loads(gh("api", "-X", "PUT", "repos/{owner}/{repo}/interaction-limits", "-f",
                            f"limit={limit['limit']}", "-f", "expiry=six_months"))
        if new["expires_at"] <= limit["expires_at"]:
            raise ValueError
    except (github.Stop, ValueError, KeyError, TypeError):
        return f"{state}, NOT renewed"
    return f"interaction limit renewed until {new['expires_at'][:10]}"


def privacy_line():
    return "privacy: " + ", ".join((hooks_state(), identity_state(), list_state(), allowed_state(), hosted_state(),
                                    limit_state()))


def seeds_state(seeds):
    """What is wrong with the files `tools.accounts seeds` writes, `seeds` and the two that the check reads, else ""."""
    files = [seeds, check_personal.values_path(), check_personal.reply_path()]
    if check_personal.newest_session() is None:
        return ""
    if not all(os.path.isfile(f) for f in files):
        return "missing"
    return "older than the newest capture" if check_personal.out_of_date(*files) else ""


def refresh_seeds(seeds):
    """Write the files again and add the new names to the local list. (what to say of it, None), or (None, why not)."""
    try:
        p = subprocess.run([sys.executable, "-m", "tools.accounts", "seeds", "--values", check_personal.values_path()],
                           cwd=ROOT, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return None, ""
    m = re.search(r"^values: (\d+) numbers", p.stdout, re.M)
    if p.returncode or not m or personal("--seed", "--seed-from", str(seeds))[0] != 0:
        said = p.stderr.strip().splitlines()
        return None, f": {said[0]}" if len(said) == 1 else ""  # its own refusal, not a traceback
    unread = re.search(r"^stream folders not read: ([1-9]\d* .*);", p.stdout, re.M)
    return f"{m[1]} values" + (f"; stream folders not read: {unread[1]}" if unread else ""), None


def seeds_line():
    """Refresh the files when they are missing or out of date, and say so; "" when nothing was to do."""
    try:
        seeds = paths.work_dir("keys") / "account-seeds.txt"
    except paths.InsideRepoError:
        return "account seeds: not checked (the work folder is inside the source tree)"
    state = seeds_state(seeds)
    if not state:
        return ""
    done, why = refresh_seeds(seeds)
    if done is None or seeds_state(seeds):  # a capture can have come in meanwhile
        return f"account seeds: {seeds_state(seeds) or state} {SEEDS_HINT}{why or ''}"
    return f"account seeds: refreshed ({done})"


def journal_heads(notes, n=3):
    """The newest headings of NOTES/docs/journal.md."""
    try:
        text = (notes / "docs" / "journal.md").read_text(encoding="utf-8")
    except FileNotFoundError:
        return ["none, the notes checkout has no journal"]
    heads = [h for h in re.findall(r"^## (.+)$", text, re.M) if not h.startswith("`<")]
    return heads[-n:]


def queue_lines(folder):
    """The task queue in the notes: how many items, how many in each section, and the ones that are claimed."""
    try:
        text = queue_row.read_queue(folder)
        rows = [r for r in queue_row.read_tables(text)[0] if queue_row.id_of(r)]
    except notes.Stop as e:
        return [f"queue: cannot be read ({e}); say so before claiming"]
    claimed = [queue_row.id_of(r) for r in rows
               if "status" in r.columns and queue_row.CLAIMED.match(r.cells[queue_row.column(r, "Status")])]
    sections = collections.Counter(r.section for r in rows)
    return [f"queue: {len(rows)} items (scripts/queue_row.py list)", *(f"  {n:>3} {name}" for name, n in sections.items()),
            f"  claimed: {', '.join(claimed) or 'none'}",
            *([f"  {'; '.join(double.values())}: no command writes until {queue_row.QUEUE} is corrected"]
              if (double := queue_row.doubles(text)) else [])]


def pc_line():
    """The runs on the PC whose results are not back, from this machine's tickets (no call to the PC), or None. Without
    a PC config scripts/pc.py says so, and that is not a line for here."""
    first = run(sys.executable, "scripts/pc.py", "runs", "--local").partition("\n")[0]
    return f"{first} (scripts/pc.py runs)" if re.fullmatch(r"pc runs not fetched: [1-9]\d*", first) else None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--no-sync", action="store_true", help="skip uv sync")
    a = ap.parse_args(argv)

    if not a.no_sync:
        p = subprocess.run(["uv", "sync", "-q"], cwd=ROOT)
        print(f"uv sync: {'ok' if p.returncode == 0 else 'FAILED'}")
    run("git", "fetch", "-q", "origin")
    branch = run("git", "branch", "--show-current")
    behind = run("git", "rev-list", "--count", "HEAD..origin/main")
    dirty = len(run("git", "status", "--porcelain").splitlines())
    print(f"branch {branch}, {behind} commits behind origin/main, {dirty} uncommitted paths")

    seeds = seeds_line()  # first: the check behind the next line refuses to run with old files
    print(privacy_line())
    if seeds:
        print(seeds)
    try:
        folder = paths.notes_dir()
    except paths.InsideRepoError:
        folder = None
        print("notes: folder refused, it is this repository or inside a source tree")
    outside = {}
    if folder:
        print(f"notes: {folder.name} ok")
        print("\n" + "\n".join(queue_lines(folder)))
    else:
        print("queue: not available (no notes checkout)")

    try:
        prs, outside["pull request"] = github.pull_requests(gh, "open")
    except github.Stop:
        prs = []
    print(f"\nopen pull requests: {len(prs)}")
    for p in prs:
        print(f"  #{p['number']} {p['headRefName']}: {p['title'][:100]}")
    if github.outside_line(outside):
        print("\n" + github.outside_line(outside))

    pc = pc_line()
    if pc:
        print(f"\n{pc}")

    if folder:
        print("\nnewest journal sections: " + " | ".join(journal_heads(folder)))


if __name__ == "__main__":
    main()
