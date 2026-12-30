#!/usr/bin/env python3
"""PreToolUse gate: refuses what agents must never do, whatever the permission mode.

Why: rules in prose were broken: a kill by name can close the maintainer's editor, and long sleeps and polling loops hold a
session up. Agents never push, merge, deploy or write to a live database (maintainer decision 2026-12-29).

This stops mistakes, not a program that hides what it does: a script file can still call git. The read-only GitHub token
is the barrier for that. Runs under the system's Python 3.9, standard library only. Reads the hook's JSON on stdin and
exits 2 with a reason to refuse; input it cannot read is refused too.

Folders (maintainer rules 2026-12-29). A subagent changes files only in its own worktree, `.claude/worktrees/NAME/`,
never in the main checkout or in another agent's folder: its Edit and Write calls, and in a shell command a redirect, a
copy, a move, an edit in place, a git command that writes, and program text that writes to a path there. Nobody deletes
outside the folder they work in: the session in its checkout, an agent in its worktree, both in the temporary folders.
A variable is read when the same command sets it to plain text, and a path that starts with written-out folders counts
by them; any other variable cannot be read here and is refused as a target. A stored credential is not read by its
file either: by a command that reads files, by program text that gives the file's name to a call, or by the Read tool.
Where a call comes from is the hook's `cwd`; `cd` inside one command is followed. What a started program does to files
(a formatter, an installer) is not seen here. A subagent changes no gate: neither the hooks nor the settings, by the edit
tools, by a shell command that names them as its target, or by program text that writes and names them.
"""
import json
import os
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
LONG_JOB = 600  # seconds: over this, the description says how long and why (maintainer rule 2026-12-29)
PC_LONG = {"gate", "parity", "wait", "start", "spool"}  # the verbs of scripts/pc.py that wait for a run
HOW_LONG = re.compile(r"\b\d+(?:\.\d+)?\s*(?:(?:to|-)\s*\d+\s*)?-?\s*(?:m|mins?|minutes?|h|hrs?|hours?|s|secs?|seconds?)\b|half an hour", re.I)
NUMBER = r"(?:\d+\.?\d*|\.\d+)"
GT = "\ufffe"  # stands for a `>` inside quotes, which is no redirect
UNKNOWN = "/?"  # the folder after a `cd` that cannot be read here: nobody's
WORKTREE = re.compile(r"^(.*?)/\.claude/worktrees/([^/]+)")
TEMPORARY = re.compile(r"^(?:/private)?(?:/tmp|/var/folders)(?:/|$)|/scratchpad(?:/|$)|^/dev/(?:null|stdout|stderr|tty|fd/\d+)$")
SECRET_NAMES = (r"\.netrc|\.git-credentials|\.credentials\.json|\.pgpass|\.pypirc|\.npmrc|id_(?:rsa|dsa|ecdsa|ed25519)(?:_[\w-]+)?"
                r"|[\w.-]+\.keychain(?:-db)?|gh/hosts\.yml|\.aws/credentials|\.docker/config\.json"
                r"|\.env(?!\.(?:example|sample|template)$)(?:\.[\w-]+)*")
SECRET_FILE = re.compile(r"(?:^|/)(?:" + SECRET_NAMES + r")$|(?:^|/)(?:\.ssh|\.config/gh|\.aws|\.gnupg)(?:/\*?)?$")
SECRET_READ = re.compile(r"""\(\s*[rfb]?['"](?:[^'"\n]*/)?(?:""" + SECRET_NAMES + r""")['"]""")  # the name as a call's argument
SECRET_ENV = re.compile(r"\$\{?(?:GH|GITHUB)_TOKEN\b|^(?:GH|GITHUB)_TOKEN$")
READERS = {"cat", "head", "tail", "less", "more", "bat", "base64", "xxd", "od", "hexdump", "strings", "awk", "sed", "cut", "sort",
           "uniq", "wc", "nl", "tac", "diff", "cmp", "tar", "zip", "gzip", "open", "source", ".", "pbcopy", "jq", "yq", "tr", "curl"}
SEARCHERS = {"grep", "egrep", "fgrep", "rg", "ag", "ack"}  # their first plain word is a pattern, no file
COPIERS = {"cp", "mv", "ln", "rsync", "install"}  # their last plain word is where it goes
DELETERS = {"rm", "rmdir", "unlink", "shred", "truncate", "trash"}
GIT_WRITES = {"add", "am", "apply", "branch", "checkout", "cherry-pick", "clean", "commit", "merge", "mv", "pull", "rebase", "reset",
              "restore", "revert", "rm", "stash", "switch", "tag", "update-ref", "worktree"}
WRITE_SIGN = re.compile(r"write_text|write_bytes|open\([^)\n]*,\s*['\"][wax]|\.unlink\(|rmtree|os\.remove|os\.rename|shutil\.(?:copy|move)")
CALL = {"cwd": None, "own": None, "repo": None, "agent": False, "long": False}  # who asks; cwd None: a text without a caller

NO_PUSH = "Agents never push, merge or write to GitHub. Commit locally and tell the maintainer what is ready to ship."
NO_DEPLOY = "Agents never deploy. Say what is ready; the maintainer deploys."
NO_DB = "Agents only read battles.db and site.db: open them with file:PATH?mode=ro. Writes go through the approved tools."
NO_KILL = "No kill by name or pattern: it has closed the maintainer's editor. Stop your own task by its task id."
NO_WAIT = "No long sleep or polling loop in the foreground. Start the command with run_in_background and wait for its notice."
NO_SECRET = "Agents never read a stored credential."
NO_ESTIMATE = ("This may run for over 10 minutes. Say in the command's description how long and why, with a number "
               "(for example: 'about 15 min: every test of the tree'), and start it in the background.")
NO_GATES = "A subagent may not change the gates that hold it. Report what should change."
GATE = re.compile(r"/\.claude/(?:hooks(?:/|$)|settings[^/]*$)")
GATE_TEXT = re.compile(r"\.claude\W{1,12}(?:hooks|settings)")  # in program text, its parts joined or apart
BUDGET = "gamelab-agent-budget"  # the folder where agent_limit.py counts a subagent's calls
NO_DELETE = ("Delete only inside the folder you work in or a temporary folder, by a path written out (no variable that this "
             "command does not set). What you did not make is not yours to remove: say what should go and why.")
NO_FOLDER = ("A subagent changes files only in its own worktree under .claude/worktrees/, never in the main checkout or "
             "another agent's folder. Work in your worktree, or hand back what should change there.")


def caller(event):
    """Where the call comes from: its folder, the folder it may change and delete in, and the checkout that holds both.
    The session's own folder is the checkout or worktree it was started in, wherever a `cd` has brought it since."""
    cwd = str(event.get("cwd") or "")
    project = os.environ.get("CLAUDE_PROJECT_DIR") or cwd
    here, base = WORKTREE.match(cwd), WORKTREE.match(project)
    repo = here[1] if here else base[1] if base else project
    agent = bool(event.get("agent_id"))
    own = (here[0] if here else None) if agent else (base[0] if base else project)
    return {"cwd": cwd, "own": own, "repo": repo, "agent": agent, "long": False}


def within(path, folder):
    return bool(folder) and (path == folder or path.startswith(folder.rstrip("/") + "/"))


def place(word, cwd):
    """The absolute path that a word of a command names, or None when it cannot be read here: a command, a variable
    that the command did not set, unless written-out folders stand before it and no `..` after."""
    word = re.sub(r"^~(?=/|$)", os.path.expanduser("~"), word)
    if "$" in word:
        head, _, tail = word.partition("$")
        if "/" not in head or ".." in tail or "`" in word or "$(" in word:
            return None
        word = head + re.sub(r"\$\{[^}]*\}|\$\w+", "VAR", "$" + tail)
    if "`" in word or "$" in word or word.startswith("~") or (cwd in (None, UNKNOWN) and not word.startswith("/")):
        return None
    return os.path.normpath(os.path.join(cwd or "/", word))


def not_mine(word, cwd):
    """A delete of `word` is refused: it is neither in the caller's own folder nor in a temporary one, or it is the
    folder that git or the worktrees live in."""
    path = place(word, cwd)
    if path is None or path.rsplit("/", 1)[-1] == ".git" or re.search(r"/\.claude(?:/worktrees)?$", path):
        return True
    return not (TEMPORARY.search(path) or within(path, CALL["own"]))


def foreign(word, cwd):
    """For a subagent: `word` lies in the checkout and not in the agent's own worktree. What cannot be read counts."""
    if not CALL["agent"]:
        return False
    path = place(word, cwd)
    if path is None:
        return True
    return within(path, CALL["repo"]) and not within(path, CALL["own"]) and not TEMPORARY.search(path)


def is_gate(word, cwd):
    """For a subagent: `word` is one of the hooks or settings files, or their folder. A copy in a temporary folder is none."""
    path = place(word, cwd) if CALL["agent"] else None
    return path is not None and bool(GATE.search(path)) and not TEMPORARY.search(path)


def gate_reason(name, words, args, outs, cwd):
    """A subagent's command that writes, moves, deletes or restores a gate. One that reads it passes."""
    if not CALL["agent"]:
        return None
    plain = [w for w in args if not w.startswith("-")]
    targets = list(outs)
    if name in DELETERS or name in ("tee", "touch", "mkdir", "patch", "chmod"):
        targets += plain
    elif name in COPIERS and plain:
        into = plain[-1].rstrip("/")
        targets += [into, *(into + "/" + w.rstrip("/").rsplit("/", 1)[-1] for w in plain[:-1])]
        targets += plain[:-1] if name == "mv" else []
    elif name == "dd":
        targets += [w[3:] for w in plain if w.startswith("of=")]
    elif name == "find":
        targets += find_deletes(args) or []
    elif name in ("sed", "perl") and any(re.match(r"-[a-zA-Z]*i|--in-place", w) for w in args):
        targets += plain[1:]
    elif name == "git":
        verb, cwd = git_parts(words, cwd)
        targets += verb[1:] if verb[0] in ("checkout", "restore", "rm", "mv", "clean") else []
    return NO_GATES if any(is_gate(w, cwd) for w in targets) else None


def redirects(words):
    """(the words that are arguments, the files written to, the files read from) of one simple command."""
    args, outs, ins, i = [], [], [], 0
    while i < len(words):
        w = words[i]
        i += 1
        if re.match(r"\d*<<", w):  # a heredoc: its marker is no file
            i += w.rstrip("-") in ("<<", "0<<")
            continue
        m = re.match(r"(?:\d*|&)(>>?|<)(.*)$", w)
        if not m:
            args.append(w)
            continue
        target = m[2]
        if not target and i < len(words):
            target, i = words[i], i + 1
        if target and not target.startswith("&"):
            (ins if m[1] == "<" else outs).append(target)
    return args, outs, ins


def git_parts(words, cwd):
    """(the verb and what follows it, the folder the command works in or None when that cannot be read)."""
    at = cwd
    for i, w in enumerate(words):
        if w in ("-C", "--git-dir", "--work-tree") and i + 1 < len(words):
            at = place(words[i + 1], at) if at is not None or words[i + 1].startswith("/") else None
    return git_verb(words), at


def git_writes(verb):
    """Whether this git command changes the repository it works in: the forms that only list do not."""
    name, rest = verb[0], verb[1:]
    options, plain = [w for w in rest if w.startswith("-")], [w for w in rest if not w.startswith("-")]
    if name not in GIT_WRITES:
        return False
    if name in ("branch", "tag"):
        if any(re.match(r"-[dDmMcCfu]$|--(?:delete|move|copy|force|set-upstream|unset-upstream|edit-description)", o) for o in options):
            return True
        lists = any(re.match(r"-[alrvn]+$|--(?:list|all|remotes|contains|no-contains|merged|no-merged|points-at|show-current|"
                             r"verbose|sort|format)", o) for o in options)
        return bool(plain) and not lists
    if name == "worktree":
        return rest[:1] != ["list"]
    if name == "stash":
        return rest[:1] not in (["list"], ["show"])
    if name == "apply":
        return not any(o in ("--check", "--stat", "--numstat", "--summary") for o in options)
    if name == "clean":
        return not any(o == "--dry-run" or re.match(r"-[a-zA-Z]*n", o) for o in options)
    return True


def git_folder_reason(words, cwd):
    verb, at = git_parts(words, cwd)
    if not git_writes(verb):
        return None
    scratch = at is not None and bool(TEMPORARY.search(at))
    if CALL["agent"] and not scratch:
        rest = verb[1:]
        if verb[0] == "worktree" and (rest[:1] == ["prune"] or (rest[:1] == ["remove"] and any(
                not_mine(w, at) for w in rest[1:] if not w.startswith("-")))):
            return NO_DELETE
        if verb[0] == "stash" and (rest[:1] == ["clear"] or (rest[:1] == ["drop"] and len(rest) < 2)):
            return NO_DELETE  # the stash is shared by every worktree: only an entry named by the caller goes
        if verb[0] == "branch" and (any(w == "-D" for w in rest) or ("--force" in rest and "--delete" in rest)):
            return NO_DELETE
        if (verb[0] == "branch" and any(w in ("-f", "--force") for w in rest) and any(w in ("main", "master") for w in rest)) or \
                (verb[0] == "update-ref" and any(re.search(r"refs/heads/(?:main|master)$", w) for w in rest)):
            return NO_FOLDER
    if foreign(".", at) if at is not None else CALL["agent"]:
        return NO_FOLDER
    if verb[0] == "clean" and (at is None or not_mine(".", at)):
        return NO_DELETE
    return None


def find_deletes(args):
    """The folders a `find` deletes in, or None when it deletes nothing."""
    acts = [args[i + 1].rsplit("/", 1)[-1] for i, w in enumerate(args[:-1]) if w in ("-exec", "-execdir", "-ok", "-okdir")]
    if "-delete" not in args and not any(a in DELETERS or a == "mv" for a in acts):
        return None
    roots = []
    for w in args:
        if w.startswith(("-", "(", "!")):
            break
        roots.append(w)
    return roots or ["."]


def folder_reason(name, words, cwd):
    """The folder rules for one simple command that runs in `cwd`."""
    if CALL["cwd"] is None:
        return None
    args, outs, _ = redirects(words if re.match(r"(?:\d*|&)[<>]", words[0]) else words[1:])
    plain = [w for w in args if not w.startswith("-")]
    if gate_reason(name, words, args, outs, cwd):
        return NO_GATES
    if any(foreign(w, cwd) for w in outs):
        return NO_FOLDER
    if name in DELETERS and any(not_mine(w, cwd) for w in plain):
        return NO_DELETE
    if name == "find":
        roots = find_deletes(args)
        if roots is not None and any(not_mine(w, cwd) for w in roots):
            return NO_DELETE
    if name == "mv" and any(not_mine(w, cwd) for w in plain[:-1]):
        return NO_DELETE
    if name == "git":
        return git_folder_reason(words, cwd)
    if name in COPIERS and plain and foreign(plain[-1], cwd):
        return NO_FOLDER
    if name in ("tee", "touch", "mkdir") and any(foreign(w, cwd) for w in plain):
        return NO_FOLDER
    if (name == "sed" and any(re.match(r"-[a-zA-Z]*i|--in-place", w) for w in args)) or \
            (name == "perl" and any(re.match(r"-[a-zA-Z]*i", w) for w in args)):
        if any(foreign(w, cwd) for w in plain[1:]):
            return NO_FOLDER
    return None


def piped_delete(before, cwd):
    """`... | xargs rm`: what is deleted comes from the command before. Refused unless that one lists inside the caller's
    own folder or a temporary one."""
    if CALL["cwd"] is None:
        return None
    before = bare(before) if before else []
    name = before[0].rsplit("/", 1)[-1] if before else ""
    args = redirects(before[1:])[0] if before else []
    if name == "find":
        roots = [w for w in args[:next((i for i, w in enumerate(args) if w.startswith(("-", "(", "!"))), len(args))]] or ["."]
    elif name in ("ls", "echo", "printf"):
        roots = [w for w in args if not w.startswith("-")] or ["."]
    elif name == "git" and git_verb(before)[0] == "ls-files":
        roots = ["."]
    else:
        return NO_DELETE
    return NO_DELETE if any(not_mine(w, cwd) for w in roots) else None


def secret_reason(name, words):
    """A stored credential named to a command that reads files; a pattern, a destination and a mention are none."""
    args, _, ins = redirects(words[1:])
    if any(SECRET_FILE.search(w) for w in ins):
        return NO_SECRET
    if name in ("echo", "printf", "printenv", "env") and any(SECRET_ENV.search(w) for w in args):
        return NO_SECRET
    plain = [w.lstrip("@") for w in args if not w.startswith("-")]
    if name in SEARCHERS:
        plain = plain[1:]
    elif name in COPIERS:
        plain = plain[:-1]
    elif name not in READERS:
        return None
    return NO_SECRET if any(SECRET_FILE.search(w) for w in plain) else None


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


def masked(text):
    """`text` without its comments, with GT for each `>` inside quotes, and with the redirect forms that would be read as
    two commands written plainly: `2>&1` goes, `&>` and `>|` become `>`."""
    out, quote, i = [], "", 0
    while i < len(text):
        c = text[i]
        if c == "\\" and quote != "'" and i + 1 < len(text):
            out.append(text[i:i + 2])
            i += 2
            continue
        if quote:
            quote = "" if c == quote else quote
            out.append(GT if c == ">" else c)
        elif c in "'\"":
            quote = c
            out.append(c)
        elif c == "#" and (i == 0 or text[i - 1] in " \t\n;"):
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        else:
            out.append(c)
        i += 1
    text = re.sub(r"\d*>&(?:\d+|-)(?!\w)|\d*<&(?:\d+|-)(?!\w)", " ", "".join(out))
    return re.sub(r">\|", ">", re.sub(r"&>(>?)", r">\1", text))


def assigned(text):
    """The variables that this command sets to plain text, the loop variables over plain words, and TMPDIR."""
    found = {"TMPDIR": "/tmp"}
    for name, value in re.findall(r"(?:^|[;&|\n(]|\bexport\s|\blocal\s)\s*([A-Za-z_]\w*)=(\"[^\"$`\n]*\"|'[^'\n]*'|[^\s;&|()$`'\"]*)(?=[\s;&|)]|$)",
                                  text):
        found[name] = value.strip("'\"")
    for name in re.findall(r"\b([A-Za-z_]\w*)=\"?\$\(\s*mktemp\b[^)]*\)", text):
        found[name] = "/tmp/mktemp"
    for name, items in re.findall(r"\bfor\s+(\w+)\s+in\s+([^;\n]*)[;\n]", text):
        words = items.split()
        if words and not re.search(r"[$`*?{~]|\.\.", items) and not any(w.startswith("/") for w in words):
            found[name] = words[0]
    return found


def filled(text, found):
    return re.sub(r"\$(\w+)|\$\{(\w+)\}", lambda m: found.get(m[1] or m[2], m[0]), text)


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


def gh_reason(words, background=False):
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
    if words[1:3] == ["auth", "status"] and any(w in ("-t", "--show-token") for w in words):
        return NO_SECRET
    if words[1:3] == ["run", "watch"] and not background:
        return NO_WAIT
    return None if tuple(words[1:3]) in GH_READ else NO_PUSH


def started(name, rest):
    """(the script or module that a command starts, its arguments): python's first argument, else the command itself."""
    if PYTHON.match(name):
        for i, w in enumerate(rest):
            if w == "-c":
                return "", []
            if w == "-m":
                return (rest[i + 1:i + 2] or [""])[0], rest[i + 2:]
            if not w.startswith("-"):
                return w.rsplit("/", 1)[-1], rest[i + 1:]
        return "", []
    return name, rest


def long_job(name, rest):
    """A command known to take over LONG_JOB seconds: the gates, a wait for a run on the PC, every recorded battle."""
    target, tail = started(name, rest)
    if any(w in ("--help", "-h") for w in tail):
        return False
    return target in ("gate.py", "tools.replay_all") or (target == "flame.py" and tail[:1] == ["run"]) or \
        (target == "pr_gate.py" and not any(w in ("--no-tests", "--changed") or w.startswith("--changed=") for w in tail)) or \
        (target == "pc.py" and tail[:1] and tail[0] in PC_LONG)


def python_reason(words, background=False, cwd=None):
    """For `python ARGS`: the scripts and modules that write outside, and code given with -c."""
    args = words[1:]
    for i, w in enumerate(args):
        if w == "-c":
            return text_reason(" ".join(args[i + 1:i + 2]).replace(GT, ">"), background, cwd)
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
    if SECRET_READ.search(code):
        return NO_SECRET
    return None


def code_folder(code, cwd):
    """Program text of a subagent that writes: refused when it runs in a folder that is not the agent's, or names a
    path there."""
    if not CALL["agent"] or CALL["cwd"] is None or not WRITE_SIGN.search(code):
        return None
    if GATE_TEXT.search(code) or is_gate(".", cwd):
        return NO_GATES
    if foreign(".", cwd):
        return NO_FOLDER
    for path in re.findall(r"['\"]((?:/|\.\./|~/)[^'\"\n\s{}$%*\\]*)['\"]", code):
        if foreign(path, cwd):
            return NO_FOLDER
    return None


def text_reason(code, background, cwd):
    """Everything that is asked of program text given to an interpreter."""
    return code_reason(code) or code_folder(code, cwd) or (NO_WAIT if not background and code_wait(code) else None)


def command_reason(words, background, cwd=None):
    words = bare(words)
    if not words:
        return None
    name, rest = words[0].rsplit("/", 1)[-1], words[1:]
    reason = secret_reason(name, words) or folder_reason(name, words, cwd)
    if reason:
        return reason
    if long_job(name, rest):
        CALL["long"] = True
    if name == "git":
        verb = git_verb(words)
        if verb[0] in ("push", "send-pack"):
            return NO_PUSH
        return NO_SECRET if verb[0] == "credential" else None
    if name == "gh":
        return gh_reason(words, background)
    if name == "wrangler" or name.startswith("wrangler@"):
        return None if rest[:1] and rest[0] in WRANGLER_READ else NO_DEPLOY
    if name in ("pkill", "killall"):
        return NO_KILL
    if name == "security" and rest[:1] and rest[0].startswith(("find-", "dump-", "export")):
        return NO_SECRET
    if name == "sleep" and not background and rest:
        m = re.match(rf"({NUMBER})([smhd]?)$", rest[0])
        if not m or nap(*m.groups()) >= LONG_SLEEP:  # a length that cannot be read (a variable, `infinity`) is no short one
            return NO_WAIT
    if name == "tail" and not background and any(re.match(r"-[a-zA-Z0-9]*[fF]|--follow", w) for w in rest):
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
        flag = next((i for i, w in enumerate(rest) if re.match(r"-[a-zA-Z]*c$", w)), None)
        if flag is not None and flag + 1 < len(rest):
            return shell_reason(rest[flag + 1].replace(GT, ">"), background, cwd)
        return script_reason(rest[0], rest[1:]) if rest else None
    if name == "eval":
        return shell_reason(" ".join(rest).replace(GT, ">"), background, cwd)
    if PYTHON.match(name):
        return python_reason(words, background, cwd)
    return script_reason(words[0], rest)


def nap(number, unit):
    return float(number) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[unit]


def rounds(items):
    """How often a `for` loop over `items` runs, or None when that cannot be read here."""
    seq = re.fullmatch(r"\s*(?:\$\(|`)\s*seq\s+(?:(\d+)\s+)?(?:\d+\s+)?(\d+)\s*(?:\)|`)\s*", items)
    if seq:
        return int(seq[2]) - int(seq[1] or 1) + 1
    span = re.fullmatch(r"\s*\{(\d+)\.\.(\d+)\}\s*", items)
    if span:
        return abs(int(span[2]) - int(span[1])) + 1
    return None if re.search(r"[$`*?{]", items) else len(items.split())


def loop_wait(text):
    """A `for` loop that sleeps is a polling loop when its sleeps add up to LONG_SLEEP. One that runs an unknown number
    of times is one when a round sleeps a second or more, or for a length that cannot be read."""
    text = re.sub(r"'[^']*'|\"[^\"]*\"", "''", text)  # a quoted text is no loop here; one given to a shell is read on its own
    for items, body in re.findall(r"\bfor\s+\w+\s+in\s+([^;\n]*)[;\n]\s*do\b(.*?)[;\n]\s*done\b", text, re.S) + \
            [("$", body) for body in re.findall(r"\bfor\s*\(\(.*?\)\)\s*;?\s*do\b(.*?)[;\n]\s*done\b", text, re.S)]:
        naps = re.findall(r"\bsleep\s+([^\s;&|)]+)", body)
        known = [re.fullmatch(rf"({NUMBER})([smhd]?)", n) for n in naps]
        if not naps:
            continue
        if not all(known):
            return True
        count, round_ = rounds(items), sum(nap(*k.groups()) for k in known)
        if (count is None and round_ >= 1) or (count is not None and count * round_ >= LONG_SLEEP):
            return True
    return False


def code_wait(code):
    """Program text that waits: one sleep of LONG_SLEEP or more, or a sleep inside a loop."""
    naps = re.findall(r"\bsleep\(\s*([^)\s]*)\s*\)", code)
    if any(re.fullmatch(NUMBER, n) and float(n) >= LONG_SLEEP for n in naps):
        return True
    return bool(naps) and bool(re.search(r"(?:^|;)\s*(?:while|for)\b[^\n]*:(?:[^\n]*\bsleep\(|\s*\n(?:[ \t]+[^\n]*\n)*?[ \t]+[^\n]*\bsleep\()",
                                         code + "\n", re.M))


def moved(words, cwd):
    """The folder after this simple command: a `cd` moves the ones that follow it."""
    words = bare(words)
    if words[0:1] not in (["cd"], ["pushd"]) or cwd is None:
        return cwd
    return place(words[1] if len(words) > 1 else "~", cwd) or UNKNOWN


def split(text):
    try:
        return commands(text)
    except ValueError:  # quoting this reader does not know: split it plainly rather than let it pass unseen
        return [p.split() for p in re.split(r"[;&|\n()]+", text) if p.strip()]


def shell_reason(text, background=False, cwd=None):
    cwd = CALL["cwd"] if cwd is None else cwd
    text, bodies = without_heredocs(text)
    text = masked(text)
    text = filled(text, assigned(text))
    for opener, body in bodies:
        head = filled(masked(opener), assigned(text)).split("<<")[0]
        there = cwd
        for words in split(text[:max(text.find(head), 0)] + head)[:-1]:  # the folder where the command that reads it runs
            there = moved(words, there)
        if re.search(r"\b(sh|bash|zsh)\b(?!\S*\.)", opener.split("<<")[0]) and ">" not in opener.split("<<")[0]:
            reason = shell_reason(body, background, there)
        elif re.search(r"python[\d.]*\b", opener.split("<<")[0]):
            reason = text_reason(body, background, there)
        else:
            reason = None
        if reason:
            return reason
    for inner in re.findall(r"\$\(([^()]*)\)|`([^`]*)`", text):
        reason = shell_reason(inner[0] or inner[1], background, cwd) if any(inner) else None
        if reason:
            return reason
    if re.search(r"(?:^|[;&|\n]\s*)(?:sudo\s+)?kill\s[^;&|\n]*(?:\$\(|`)\s*(?:pgrep|ps)\b", text) or \
            re.search(r"\bpgrep\b[^;&\n]*\|\s*xargs\s+(?:-\S+\s+)*kill\b", text):
        return NO_KILL
    if not background and re.search(r"(?:^|[;&|\n]\s*)(?:while|until)\b.*?\bdo\b.*?\bsleep\b", text, re.S):
        return NO_WAIT
    if not background and loop_wait(text):
        return NO_WAIT
    slept, before = 0.0, None
    for words in split(text):
        reason = command_reason(words, background, cwd)
        plain = bare(words)
        if not reason and words[0].rsplit("/", 1)[-1] == "xargs" and plain and (plain[0].rsplit("/", 1)[-1] in DELETERS):
            reason = piped_delete(before, cwd)
        if reason:
            return reason
        m = re.match(rf"({NUMBER})([smhd]?)$", plain[1]) if plain[:1] == ["sleep"] and len(plain) > 1 else None
        slept += nap(*m.groups()) if m else 0
        if slept >= LONG_SLEEP and not background:  # several short sleeps in one command wait as long as one long one
            return NO_WAIT
        cwd, before = moved(words, cwd), words
    return None


def brief_reason(tool_input):
    """A subagent starts only with its limits written down."""
    prompt = str(tool_input.get("prompt", ""))
    missing = [w for w in ("Scope:", "Done when:") if not re.search(r"^\W*" + w, prompt, re.M | re.I)]
    return f"Subagent brief without {' and '.join(missing)}. Add these lines so that it knows its limits and when to stop." \
        if missing else None


def estimate_reason(given):
    """A long job names its length first: one with a time limit over LONG_JOB, or a command known to take that long
    (long_job(), which shell_reason() has asked for every simple command)."""
    limit = given.get("timeout")
    long = (isinstance(limit, (int, float)) and not isinstance(limit, bool) and limit > LONG_JOB * 1000) or CALL["long"]
    return NO_ESTIMATE if long and not HOW_LONG.search(str(given.get("description", ""))) else None


def reason(event):
    tool, given = event["tool_name"], event.get("tool_input") or {}
    CALL.update(caller(event))
    if tool == "Bash":
        command = str(given.get("command", ""))
        if CALL["agent"] and BUDGET in command:
            return NO_GATES
        return shell_reason(command, bool(given.get("run_in_background"))) or estimate_reason(given)
    if tool == "Agent":
        return brief_reason(given)
    path = str(given.get("file_path") or given.get("notebook_path") or "")
    if tool == "Read":
        return NO_SECRET if SECRET_FILE.search(path) else None
    if tool in ("Edit", "Write", "NotebookEdit") and event.get("agent_id"):
        if re.search(r"/\.claude/(hooks/|settings)", path) or BUDGET in path:
            return NO_GATES
        if foreign(path, CALL["cwd"] or None):
            return NO_FOLDER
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
