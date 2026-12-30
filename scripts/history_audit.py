"""Count, over the stored sessions of this project, the mistakes that repeat and the calls a session sat silent in.

    .venv/bin/python scripts/history_audit.py                 # writes WORK/audit/history-<day>.md and prints its path
    .venv/bin/python scripts/history_audit.py --days 30       # only the sessions changed in the last 30 days
    .venv/bin/python scripts/history_audit.py --history DIR [DIR ...]   # these folders of session files instead
    .venv/bin/python scripts/history_audit.py --also DIR [DIR ...]      # this checkout's folder and these: a project
                                                                        # that was renamed or moved has several

Why: a mistake that happened becomes a check (AGENTS.md), and which mistakes repeat was a matter of memory. Claude Code
keeps every session as lines of JSON: each tool call, its result, whether it failed and when. This reads them and ranks
classes of events by how often they happened and how much time they took, so that the top ones can become checks.

The history holds private details. The report goes to the work folder beside the checkout and never into the
repository; this file states the classes and no finding. The printed line gives counts only.

What is counted, per class (a class is the tool and the first words of the command, with paths and numbers removed):

- **failed**: a tool result marked as an error, by the first line of the error with its details removed;
- **refused**: a call that a hook or a permission rule refused;
- **silent**: a call in the foreground (not `run_in_background`) that took over SILENT seconds from call to result;
- **corrected**: a message of the user that interrupts or corrects ("no", "stop", "I said", "again", "why did you").

Rank: seconds lost first (the time of the failed or silent calls), then the count. Subagents' sessions count too and
are marked. The newest `EXAMPLES` commands of a class are kept in the report so that a check can be written from them.
"""
import argparse
import collections
import datetime
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SILENT = 120  # seconds of one foreground call
EXAMPLES = 3
CORRECTION = re.compile(r"^\s*(?:no[,.! ]|nope|stop\b|don'?t\b|do not\b|wrong\b|i said\b|i told you\b|again[,.! ]|why (?:did|are|do) you\b"
                        r"|that'?s not\b|not what i\b)|\[Request interrupted by user", re.I)
REFUSAL = re.compile(r"hook error|was blocked|permission to use .* has been denied|denied this tool|requires approval|"
                     r"The user doesn't want to proceed", re.I)


def shape(text, words=4):
    """A class name from a command or an error line: its first words without paths, numbers and quoted text."""
    text = re.sub(r"<<-?\s*['\"]?\w+['\"]?.*", "<<", str(text), flags=re.S)
    text = re.sub(r"\"[^\"]*\"|'[^']*'", "'…'", text.split("\n", 1)[0])
    text = re.sub(r"(?<![\w.~/@+-])[\w.~@+-]*(?:/[\w.@+-]+)+/?", lambda m: "PATH/" + m[0].rstrip("/").rsplit("/", 1)[-1], text)
    text = re.sub(r"\b[0-9a-f]{7,40}\b|\b\d+\b", "N", text)
    return " ".join(text.split()[:words])[:90]


def call_class(name, given):
    if name == "Bash":
        command = re.sub(r"^(?:\s*(?:cd\s+\S+\s*(?:&&|;)|\w+=\S+)\s*)+", "", str(given.get("command", "")))
        return f"Bash: {shape(command)}"
    if name in ("Agent", "Task"):
        return f"{name}: {given.get('subagent_type') or 'general'}"
    return name


def moment(text):
    try:
        return datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def result_text(content):
    if isinstance(content, list):
        return " ".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
    return str(content or "")


def events(lines, agent=False):
    """(kind, class, seconds, example) for each counted event of one session file's lines."""
    calls = {}
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or not isinstance(row.get("message"), dict):
            continue
        at, content = moment(row.get("timestamp")), row["message"].get("content")
        if row.get("type") == "user" and isinstance(content, str) and not row.get("isMeta") and not agent:
            if CORRECTION.search(content):
                yield "corrected", "a message that corrects or interrupts", 0.0, ""
        for part in content if isinstance(content, list) else []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "tool_use":
                calls[part.get("id")] = (part.get("name", "?"), part.get("input") or {}, at)
            elif part.get("type") == "text" and row.get("type") == "user" and not agent and CORRECTION.search(str(part.get("text", ""))):
                yield "corrected", "a message that corrects or interrupts", 0.0, ""
            elif part.get("type") == "tool_result" and part.get("tool_use_id") in calls:
                name, given, began = calls.pop(part["tool_use_id"])
                seconds = max(0.0, at - began) if at is not None and began is not None else 0.0
                kind, example = call_class(name, given), str(given.get("command") or given.get("description") or "")[:300]
                text = result_text(part.get("content"))
                if REFUSAL.search(text[:600]):
                    yield "refused", kind, seconds, example
                elif part.get("is_error"):
                    yield "failed", f"{kind} -> {shape(text, 6)}", seconds, example
                if seconds > SILENT and not given.get("run_in_background") and name not in ("Agent", "Task", "AskUserQuestion"):
                    yield "silent", kind, seconds, example


def audit(files):
    """{(kind, class): [count, seconds, in agents, examples]} over the session files."""
    found = collections.defaultdict(lambda: [0, 0.0, 0, collections.deque(maxlen=EXAMPLES)])
    for path in files:
        agent = "subagents" in Path(path).parts
        with open(path, encoding="utf-8", errors="replace") as f:
            for kind, name, seconds, example in events(f, agent):
                row = found[kind, name]
                row[0] += 1
                row[1] += seconds
                row[2] += agent
                if example:
                    row[3].append(example)
    return found


def ranked(found, kind):
    return sorted(((name, *row) for (k, name), row in found.items() if k == kind), key=lambda r: (-r[2], -r[1], r[0]))


def report(found, files, top=25):
    lines = [f"# History audit, {datetime.date.today().isoformat()}", "",
             f"{len(files)} session files. Private: this file stays in the work folder.", ""]
    for kind, title in (("silent", f"Foreground calls over {SILENT} s"), ("failed", "Failed calls"), ("refused", "Refused calls"),
                        ("corrected", "Corrections by the user")):
        rows = ranked(found, kind)
        lines += [f"## {title}: {sum(r[1] for r in rows)} events in {len(rows)} classes, {sum(r[2] for r in rows) / 3600:.1f} h", "",
                  "| # | Class | Count | Hours | In agents |", "|---|---|---|---|---|"]
        for i, (name, count, seconds, agents, _) in enumerate(rows[:top], 1):
            lines.append(f"| {i} | `{name.replace('|', '/')}` | {count} | {seconds / 3600:.2f} | {agents} |")
        lines.append("")
        for name, _, _, _, examples in rows[:top]:
            for example in examples:
                lines.append(f"- `{name.replace('`', '')}`: `{' '.join(example.split())[:200].replace('`', '')}`")
        lines.append("")
    return "\n".join(lines)


def history_folder():
    """Claude Code's folder for the sessions of the main checkout."""
    from gamelab import paths
    return Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(paths.main_checkout().resolve()))


def session_files(folder, days=None):
    since = time.time() - days * 86400 if days else 0
    return sorted(p for p in Path(folder).rglob("*.jsonl") if p.stat().st_mtime >= since)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--history", nargs="+", metavar="DIR", help="the folders of session files (default: Claude Code's "
                    "folder for this checkout)")
    ap.add_argument("--also", nargs="+", metavar="DIR", default=[], help="more folders, beside the default one")
    ap.add_argument("--days", type=int, help="only the files changed in the last DAYS days")
    ap.add_argument("--out", help="the report's folder (default: WORK/audit)")
    a = ap.parse_args(argv)
    folders = [Path(f) for f in (a.history or [history_folder()])] + [Path(f) for f in a.also]
    missing = [f.name for f in folders if not f.is_dir()]
    if missing:
        print(f"history audit: no folder of sessions at the expected place ({', '.join(missing)})")
        return 2
    files = sorted({p for folder in folders for p in session_files(folder, a.days)})
    found = audit(files)
    if a.out:
        out = Path(a.out)
    else:
        from gamelab import paths
        out = paths.work_dir("audit")
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"history-{datetime.date.today().isoformat()}.md"
    target.write_text(report(found, files), encoding="utf-8", newline="\n")
    counts = collections.Counter()
    for (kind, _), row in found.items():
        counts[kind] += row[0]
    print(f"history audit: {len(files)} session files in {len(folders)} folders; " + ", ".join(f"{counts[k]} {k}" for k in ("silent", "failed", "refused", "corrected"))
          + f"; report: audit/{target.name} in the work folder")
    return 0


if __name__ == "__main__":
    sys.exit(main())
