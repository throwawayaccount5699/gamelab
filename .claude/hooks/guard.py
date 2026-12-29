#!/usr/bin/env python3
"""PreToolUse gate: refuses what agents must never do, whatever the permission mode.

Why: rules in prose were broken. The chat history of this project (2026-12-29) holds 174 kill-by-name commands, one of
which closed the maintainer's editor, 1,960 sleeps of 30 s or more and 1,393 polling loops. Agents never push, merge,
deploy or write to a live database (maintainer decision 2026-12-29).

This stops mistakes, not a program that hides what it does: a script file can still call git. The read-only GitHub token
is the barrier for that. Runs under the system's Python 3.9, standard library only. Reads the hook's JSON on stdin and
exits 2 with a reason to refuse; input it cannot read is refused too.
"""
import json
import re
import shlex
import sys

SEPARATORS = {";", "&", "&&", "||", "|", "|&", "(", ")", "\n", ";;"}
WRAPPERS = {"sudo", "env", "command", "exec", "nohup", "time", "nice", "caffeinate", "xargs", "builtin", "then", "do", "else",
            "if", "while", "until", "!", "{", "timeout", "gtimeout", "uv", "run", "npx", "stdbuf"}
SHELLS = {"sh", "bash", "zsh", "dash"}
PYTHON = re.compile(r"python[\d.]*$")
DATABASE = re.compile(r"(?:battles|site)\.db\b")
SCRATCH = re.compile(r"/tmp/|/var/folders/|/scratchpad/|/Backups/")  # a copy there is not the live database
CONNECT = re.compile(r"connect\(\s*[^\n]*?(?:battles|site)\.db\b[^\n]*")
GH_READ = {("pr", "view"), ("pr", "list"), ("pr", "diff"), ("pr", "checks"), ("pr", "status"), ("issue", "view"),
           ("issue", "list"), ("issue", "status"), ("repo", "view"), ("repo", "list"), ("run", "view"), ("run", "list"),
           ("run", "watch"), ("release", "view"), ("release", "list"), ("workflow", "view"), ("workflow", "list"),
           ("auth", "status"), ("label", "list"), ("ruleset", "view"), ("ruleset", "list")}
PUSHING = {"publish.py", "land.py", "pr_open.py", "ship.py"}  # these write to GitHub whatever their arguments
WRANGLER_READ = {"--version", "-v", "--help", "whoami", "types", "dev", "tail"}
LONG_SLEEP = 30  # seconds

NO_PUSH = "Agents never push, merge or write to GitHub. Commit locally and tell the maintainer what is ready to ship."
NO_DEPLOY = "Agents never deploy. Say what is ready; the maintainer deploys."
NO_DB = "Agents only read battles.db and site.db: open them with file:PATH?mode=ro. Writes go through the approved tools."
NO_KILL = "No kill by name or pattern: it has closed the maintainer's editor. Stop your own task by its task id."
NO_WAIT = "No long sleep or polling loop in the foreground. Start the command with run_in_background and wait for its notice."
NO_SECRET = "Agents never read a stored credential."


def without_heredocs(text):
    """(`text` without heredoc bodies, [(the line that opened it, its body)])."""
    lines, kept, bodies, i = text.split("\n"), [], [], 0
    while i < len(lines):
        line = lines[i]
        kept.append(line)
        i += 1
        for m in re.finditer(r"(?<!<)<<-?\s*(['\"]?)([A-Za-z_]\w*)\1", line):
            body = []
            while i < len(lines) and lines[i].strip() != m[2]:
                body.append(lines[i])
                i += 1
            i += 1
            bodies.append((line, "\n".join(body)))
    return "\n".join(kept), bodies


def commands(text):
    """The simple commands of a shell text, as word lists. ValueError when the quoting cannot be read."""
    lexer = shlex.shlex(text.replace("\\\n", " ").replace("\n", " ; "), posix=True, punctuation_chars=";&|()")
    lexer.whitespace_split, lexer.commenters = True, ""
    out, now = [], []
    for word in lexer:
        if word in SEPARATORS or (word and set(word) <= set(";&|()")):
            out.append(now)
            now = []
        else:
            now.append(word)
    return [c for c in out + [now] if c]


def live(word):
    return bool(DATABASE.search(word)) and not SCRATCH.search(word)


def bare(words):
    """`words` without leading assignments, wrappers and the wrappers' options."""
    words, wrapped = list(words), False
    while words:
        first = words[0].rsplit("/", 1)[-1]
        if re.match(r"\w+=", words[0]) or first in WRAPPERS or (wrapped and re.match(r"-|\d+[smh]?$", first)):
            wrapped = True
            words = words[1:]
        else:
            break
    return words


def git_verb(words):
    i = 1
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1
    return words[i:] or [""]


def gh_reason(words):
    if len(words) < 2 or words[1] in ("--version", "--help", "help", "search", "status"):
        return None
    if words[1] == "api":
        for i, w in enumerate(words):
            method = words[i + 1] if w in ("-X", "--method") and i + 1 < len(words) else \
                w[2:] if re.match(r"-X\w", w) else w.split("=", 1)[1] if w.startswith("--method=") else None
            if method and method.upper() != "GET":
                return NO_PUSH
        explicit = any(w in ("-X", "--method") or w.startswith(("-X", "--method=")) for w in words)
        sends = any(re.match(r"-[fF]|--(raw-)?field\b|--input\b", w) for w in words)
        return NO_PUSH if sends and not explicit else None
    if "--help" in words:
        return None
    if words[1:3] == ["auth", "token"]:
        return NO_SECRET
    return None if tuple(words[1:3]) in GH_READ else NO_PUSH


def python_reason(words):
    """For `python ARGS`: the scripts and modules that write outside, and code given with -c."""
    args = words[1:]
    for i, w in enumerate(args):
        if w == "-c":
            return code_reason(" ".join(args[i + 1:i + 2]))
        if w == "-m":
            module, rest = (args[i + 1:i + 2] or [""])[0], args[i + 2:]
            return NO_DEPLOY if module == "tools.web" and rest[:1] and rest[0] in ("publish", "takedown", "gate") else None
        if not w.startswith("-"):
            return script_reason(w, args[i + 1:])
    return None


def script_reason(path, rest):
    name = path.rsplit("/", 1)[-1]
    if "--help" in rest or "-h" in rest:
        return None
    if name in PUSHING or (name == "notes.py" and "push" in rest) or \
            (name == "issue_row.py" and rest[:1] and rest[0] not in ("show", "next")):
        return NO_PUSH
    return None


def code_reason(code):
    """Program text that is run directly: only plain signs of a refused act."""
    if re.search(r"""\bgit\b['"\s,\]\[]+(?:[^\n]{0,80}['"\s,])?push\b""", code):
        return NO_PUSH
    if re.search(r"\bgh\b['\"\s,]+pr['\"\s,]+(merge|create|close|edit|comment)\b", code):
        return NO_PUSH
    if any("mode=ro" not in c and not SCRATCH.search(c) for c in CONNECT.findall(code)):
        return NO_DB
    return None


def command_reason(words, background):
    words = bare(words)
    if not words:
        return None
    name, rest = words[0].rsplit("/", 1)[-1], words[1:]
    if name == "git":
        verb = git_verb(words)
        if verb[0] in ("push", "send-pack"):
            return NO_PUSH
        return NO_SECRET if verb[0] == "credential" else None
    if name == "gh":
        return gh_reason(words)
    if name == "wrangler" or name.startswith("wrangler@"):
        return None if rest[:1] and rest[0] in WRANGLER_READ else NO_DEPLOY
    if name in ("pkill", "killall"):
        return NO_KILL
    if name == "security" and rest[:1] and rest[0].startswith(("find-", "dump-", "export")):
        return NO_SECRET
    if name == "sleep" and not background:
        m = re.match(r"(\d+(?:\.\d+)?)([smhd]?)$", rest[0]) if rest else None
        if m and float(m[1]) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m[2]] >= LONG_SLEEP:
            return NO_WAIT
    if name == "sqlite3" and any(live(w) for w in rest):
        return None if "-readonly" in rest or any("mode=ro" in w for w in rest) else NO_DB
    if name in ("rm", "mv", "truncate", "shred", "unlink") and any(live(w) for w in rest):
        return NO_DB
    if name in ("cp", "rsync", "ln", "tee") and rest and live(rest[-1]):
        return NO_DB
    if any(re.match(r"\d?>>?", w) and live(w + (rest[i + 1] if i + 1 < len(rest) else ""))
           for i, w in enumerate(rest)):
        return NO_DB
    if name in SHELLS:
        if "-c" in rest and rest[-1] != "-c":
            return shell_reason(rest[rest.index("-c") + 1], background)
        return script_reason(rest[0], rest[1:]) if rest else None
    if name == "eval":
        return shell_reason(" ".join(rest), background)
    if PYTHON.match(name):
        return python_reason(words)
    return script_reason(words[0], rest)


def shell_reason(text, background=False):
    text, bodies = without_heredocs(text)
    for opener, body in bodies:
        if re.search(r"\b(sh|bash|zsh)\b(?!\S*\.)", opener.split("<<")[0]) and ">" not in opener.split("<<")[0]:
            reason = shell_reason(body, background)
        elif re.search(r"python[\d.]*\b", opener.split("<<")[0]):
            reason = code_reason(body)
        else:
            reason = None
        if reason:
            return reason
    for inner in re.findall(r"\$\(([^()]*)\)|`([^`]*)`", text):
        reason = shell_reason(inner[0] or inner[1], background) if any(inner) else None
        if reason:
            return reason
    if re.search(r"(?:^|[;&|\n]\s*)(?:sudo\s+)?kill\s[^;&|\n]*(?:\$\(|`)\s*(?:pgrep|ps)\b", text) or \
            re.search(r"\bpgrep\b[^;&\n]*\|\s*xargs\s+(?:-\S+\s+)*kill\b", text):
        return NO_KILL
    if not background and re.search(r"(?:^|[;&|\n]\s*)(?:while|until)\b.*?\bdo\b.*?\bsleep\b", text, re.S):
        return NO_WAIT
    try:
        parts = commands(text)
    except ValueError:  # quoting this reader does not know: split it plainly rather than let it pass unseen
        parts = [p.split() for p in re.split(r"[;&|\n()]+", text) if p.strip()]
    for words in parts:
        reason = command_reason(words, background)
        if reason:
            return reason
    return None


def brief_reason(tool_input):
    """A subagent starts only with its limits written down."""
    prompt = str(tool_input.get("prompt", ""))
    missing = [w for w in ("Scope:", "Done when:") if not re.search(r"^\W*" + w, prompt, re.M | re.I)]
    return f"Subagent brief without {' and '.join(missing)}. Add these lines so that it knows its limits and when to stop." \
        if missing else None


def reason(event):
    tool, given = event["tool_name"], event.get("tool_input") or {}
    if tool == "Bash":
        return shell_reason(str(given.get("command", "")), bool(given.get("run_in_background")))
    if tool == "Agent":
        return brief_reason(given)
    if tool in ("Edit", "Write") and event.get("agent_id") and \
            re.search(r"/\.claude/(hooks/|settings)", str(given.get("file_path", ""))):
        return "A subagent may not change the gates that hold it. Report what should change."
    return None


def main():
    try:
        why = reason(json.load(sys.stdin))
    except Exception as e:  # fail closed: a gate that cannot read its input must not open
        why = f"The guard could not read this call ({type(e).__name__}), so it is refused."
    if why:
        print(why, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
