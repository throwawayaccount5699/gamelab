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
Every value that the same command gives a variable is tried, in whatever order, branch or loop it stands, and one that is
refused refuses the command; a path that starts with written-out folders counts by them; any other variable cannot be read
here and is refused as a target. A stored credential is not read by its
file either: by a command that reads files, by program text that gives the file's name to a call, or by the Read tool.
Where a call comes from is the hook's `cwd`; `cd` inside one command is followed. What a started program does to files
(a formatter, an installer) is not seen here. A subagent changes no gate: neither the hooks nor the settings, by the edit
tools, by a shell command that names them as its target, or by program text that writes and names them. A call that
takes longer than TIME_LIMIT to read is refused: a hook that runs into the limit of settings.json does not refuse.
"""
import itertools
import json
import os
import re
import shlex
import signal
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
TIME_LIMIT = 3  # seconds; settings.json gives this hook 10
GT, LT = "\ufffe", "\uffff"  # stand for a `>` and a `<` inside quotes or a sum, which are no redirect
OPEN, SHUT = "\ufdd3", "\ufdd4"  # for a `(` and a `)` inside quotes, which open and close nothing
QUOTED, SUM, LINE = "\ufdd0", "\ufdd1", "\ufdd2"  # before a variable inside double quotes; for a `$((sum))`; for a quoted newline
VARIABLE = re.compile(QUOTED + r"*\$(?:(\w+)|\{(\w+)\})")
REDIRECT = re.compile(r"&>>?|<<<|<<@\d+@|<<-?|>>|>\||<>|[<>]&(?:(?:\d+|-)(?!\w))?|[<>]")
MARKER = re.compile(r"[ \t]*((?:'[^'\n]*'|\"[^\"\n]*\"|\\.|[^\s;&|()<>`'\"\\])+)")  # the word after `<<`
DOUBLE = re.compile(r"\$?\(\(((?:[^()'\"`\n]|\([^()'\"`\n]*\))*)\)\)")  # a sum, or two subshells
NO_SUM = re.compile(r"\w[ \t]+[\w./$~]|\.\.|\$\(")  # inside DOUBLE: a command
INNER = re.compile(r"(\$?)\(([^()]*)\)|`([^`]*)`")  # a `$( )`, a plain group, backticks
UNKNOWN = "/?"  # the folder after a `cd` that cannot be read here: nobody's
WORKTREE = re.compile(r"^(.*?)/\.claude/worktrees/([^/]+)")
TEMPORARY = re.compile(r"^(?:/private)?(?:/tmp|/var/folders)(?:/|$)|/scratchpad(?:/|$)|^/dev/(?:null|stdout|stderr|tty|fd/\d+)$")
SECRET_NAMES = (r"\.netrc|\.git-credentials|\.credentials\.json|\.pgpass|\.pypirc|\.npmrc|id_(?:rsa|dsa|ecdsa|ed25519)(?:_[\w-]+)?"
                r"|[\w.-]+\.keychain(?:-db)?|gh/hosts\.yml|\.aws/credentials|\.docker/config\.json"
                r"|\.env(?!\.(?:example|sample|template)$)(?:\.[\w-]+)*"
                r"|keys/[^/'\"\n]*\.(?:key|password|email|token|cipher)|gamelab-ship/[^/'\"\n]*\.token")
SECRET_FILE = re.compile(r"(?:^|/)(?:" + SECRET_NAMES + r")$|(?:^|/)(?:\.ssh|\.config/gh|\.config/gamelab-ship|\.aws|\.gnupg)(?:/\*?)?$")
SECRET_READ = re.compile(r"""\(\s*[rfb]?['"](?:[^'"\n]*/)?(?:""" + SECRET_NAMES + r""")['"]""")  # the name as a call's argument
SECRET_ENV = re.compile(r"\$\{?(?:GH|GITHUB)_TOKEN\b|^(?:GH|GITHUB)_TOKEN$")
READERS = {"cat", "head", "tail", "less", "more", "bat", "base64", "xxd", "od", "hexdump", "strings", "awk", "sed", "cut", "sort",
           "uniq", "wc", "nl", "tac", "diff", "cmp", "tar", "zip", "gzip", "open", "source", ".", "pbcopy", "jq", "yq", "tr", "curl"}
SEARCHERS = {"grep", "egrep", "fgrep", "rg", "ag", "ack"}  # their first plain word is a pattern, no file
COPIERS = {"cp", "mv", "ln", "rsync", "install"}  # their last plain word is where it goes
DELETERS = {"rm", "rmdir", "unlink", "shred", "truncate", "trash"}
GIT_WRITES = {"add", "am", "apply", "branch", "checkout", "cherry-pick", "clean", "commit", "merge", "mv", "pull", "rebase", "reset",
              "restore", "revert", "rm", "stash", "switch", "tag", "update-ref", "worktree"}
DB_NAME = r"""[rfb]?['"]([^'"\n]*(?:battles|site)\.db)['"]"""
DB_WRITES = [re.compile(r) for r in (
    r"\bopen\(\s*" + DB_NAME + r"""\s*,\s*(?:mode\s*=\s*)?['"][^'"\n]*[wax+]""",
    r"\bos\.(?:remove|unlink|truncate|rename|replace)\([^)\n]*?" + DB_NAME,
    r"\bshutil\.(?:copy\w*|move)\([^)\n]*,\s*" + DB_NAME,
    r"\bPath\(\s*" + DB_NAME + r"\s*\)\.(?:unlink|write_\w+|rename|replace|touch)\(")]
DB_ATTACH = re.compile(r"\battach\b|\binto\b|^\s*\.\w+", re.I)  # SQL and commands of sqlite3 that open another file
DB_WRITABLE = re.compile(r"(?:battles|site)\.db\b(?!\?[^'\"\s]*mode=ro\b)")
PACKERS = {"gzip", "gunzip", "bzip2", "xz", "zstd"}  # they replace the file, unless told to keep it
WRITE_SIGN = re.compile(r"write_text|write_bytes|open\([^)\n]*,\s*['\"][wax]|\.unlink\(|rmtree|os\.remove|os\.rename|shutil\.(?:copy|move)")
CALL = {"cwd": None, "own": None, "repo": None, "agent": False, "long": False}  # who asks; cwd None: a text without a caller

NO_PUSH = "Agents never push, merge or write to GitHub. Commit locally and tell the maintainer what is ready to ship."
NO_DEPLOY = "Agents never deploy. Say what is ready; the maintainer deploys."
NO_DB = "Agents only read battles.db and site.db: open them with file:PATH?mode=ro. Writes go through the approved tools."
NO_KILL = "No kill by name or pattern: it has closed the maintainer's editor. Stop your own task by its task id."
NO_WAIT = "No long sleep or polling loop in the foreground. Start the command with run_in_background and wait for its notice."
NO_SECRET = "Agents never read a stored credential."
NO_WINDOWS = "A subagent starts no Windows shell and no second WSL: they hold logins and rights of their own. Say what is needed."
NO_ESTIMATE = ("This may run for over 10 minutes. Say in the command's description how long and why, with a number "
               "(for example: 'about 15 min: every test of the tree'), and start it in the background.")
NO_GATES = "A subagent may not change the gates that hold it. Report what should change."
GATE = re.compile(r"/\.claude/(?:hooks(?:/|$)|settings[^/]*$)")
GATE_TEXT = re.compile(r"\.claude\W{1,12}(?:hooks|settings)")  # in program text, its parts joined or apart
BUDGET = "gamelab-agent-budget"  # the folder where agent_limit.py counts a subagent's calls
NO_DELETE = ("Delete only inside the folder you work in or a temporary folder, by a path written out (no variable that this "
             "command does not set). What you did not make is not yours to remove: say what should go and why.")
NO_TIME = (f"The guard could not read this command within {TIME_LIMIT} seconds, so it is refused. Split it into smaller commands, "
           "or put the work in a script file.")
NO_FOLDER = ("A subagent changes files only in its own worktree under .claude/worktrees/, never in the main checkout or "
             "another agent's folder. Work in your worktree, or hand back what should change there.")


def is_agent(event):
    """A subagent has an `agent_id`; a session of `claude -p --agent NAME` has only an `agent_type`."""
    return event.get("agent_id") or event.get("agent_type")


def caller(event):
    """Where the call comes from: its folder, the folder it may change and delete in, and the checkout that holds both.
    The session's own folder is the checkout or worktree it was started in, wherever a `cd` has brought it since."""
    cwd = str(event.get("cwd") or "")
    project = os.environ.get("CLAUDE_PROJECT_DIR") or cwd
    here, base = WORKTREE.match(cwd), WORKTREE.match(project)
    repo = here[1] if here else base[1] if base else project
    agent = bool(is_agent(event))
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
    args, outs, _ = redirects(words[1:])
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


def scanned(text):
    """(`text` as commands() can split it, its heredocs). Comments and heredoc bodies are gone, `>` and `<` inside quotes
    and sums are GT and LT, `$'...'` is an ordinary quote, and every redirect is a word of its own: `2>&1` goes; `&>`,
    `>&` and `>|` become `>`. Heredoc N leaves `<<@N@` and is [what stands before it on its line, its body, whether the
    shell runs the body's `$( )`, its place in the text]. One that never ends may be none: its body stays in the text too."""
    out, found, waiting, stack, i = [], [], [], [""], 0  # stack: the open `"`, `(` and backticks
    signs = {ord(">"): GT, ord("<"): LT, ord("\n"): LINE}  # in a sum
    hide = {**signs, ord("("): OPEN, ord(")"): SHUT}  # inside quotes
    while i < len(text):
        c, quoted = text[i], stack[-1] == '"'
        double = DOUBLE.match(text, i) if c in "$(" else None
        if double and (NO_SUM.search(double[1]) or (";" in double[1] and not re.search(r"\bfor\s*$", text[max(i - 9, 0):i]))):
            double = None
        redirect = REDIRECT.match(text, i) if c in "&<>" and not quoted else None
        ansi = re.compile(r"\$'((?:\\.|[^'\\])*)'", re.S).match(text, i) if c == "$" and not quoted else None
        end = i + 1
        if c == "\\":
            end = i + 2
            out.append(" " if text[i:end] == "\\\n" else text[i:end])
            goes_on = re.compile(r"(?:\\\\)+\n").match(text, i)  # inside double quotes: a line that goes on in a shell started here
            if goes_on:
                out[-1], end = (" ", goes_on.end()) if quoted else (goes_on[0][:-1] + " ", goes_on.end() - 1)
        elif double and (c == "$" or not quoted):
            end = double.end()
            out.append("$" + SUM if c == "$" else double[0].translate(signs))
        elif ansi:
            end = ansi.end()
            out.append("$" + shlex.quote(ansi[1].replace("\\'", "'").translate(hide)))
        elif c == "$":
            out.append(QUOTED + c if quoted else c)
            if text.startswith("(", end):
                out[-1], end = "$(", end + 1
                stack.append("(")
        elif c == "`":
            out.append(c)
            stack.pop() if stack[-1] == "`" else stack.append("`")
        elif c == '"':
            out.append(c)
            stack.pop() if quoted else stack.append(c)
        elif quoted:
            end = re.compile(r'[^\\"`$]+').match(text, i).end()
            out.append(text[i:end].translate(hide))
        elif c == "'":
            end = text.find("'", end) + 1 or end
            out.append(text[i:end].translate(hide))
        elif c in "()":
            out.append("$(" if c == "(" and out and out[-1].endswith("=") else c)  # `D=(...)` is no empty value
            if c == "(":
                stack.append(c)
            elif stack[-1] == "(":
                stack.pop()
        elif redirect:
            end, sign = redirect.end(), redirect[0]
            if out and not sign.startswith("&"):
                out[-1] = re.sub(r"(?<![^\s;&|()])\d+$", "", out[-1])  # the number of the stream
            marker = MARKER.match(text, end) if sign in ("<<", "<<-") else None
            if marker:
                before = "".join(out)
                waiting.append((len(found), re.sub(r"['\"\\]", "", marker[1])))
                found.append([before.rsplit("\n", 1)[-1], "", not re.search(r"['\"\\]", marker[1]), len(before)])
                out.append(" <<@%d@" % waiting[-1][0])
                end = marker.end()
            elif sign.startswith("<<"):
                out.append(" " + sign)
            else:
                out.append(" " if re.match(r"[<>]&.", sign) else
                           " " + {"&>": ">", "&>>": ">>", ">&": ">", ">|": ">", "<&": "<", "<>": ">"}.get(sign, sign) + " ")
        elif c == "#" and (i == 0 or text[i - 1] in " \t\n;"):
            end = text.find("\n", i) if "\n" in text[i:] else len(text)
        elif c == "\n":
            out.append(c)
            for n, name in waiting:
                last = re.compile(r"^[^\S\n]*" + re.escape(name) + r"[^\S\n]*$", re.M).search(text, end)
                found[n][1] = text[end:last.start() if last else len(text)]
                end = min(last.end() + 1, len(text)) if last else end
            waiting = []
        else:
            end = max(re.compile(r"[^\\'\"`$()<>&#\n]+").match(text + " ", i).end(), end) if c not in "&#" else end
            out.append(text[i:end])
        i = end
    return "".join(out), found


def unmasked(text):
    return text.translate({ord(GT): ">", ord(LT): "<", ord(QUOTED): "", ord(LINE): "\n", ord(OPEN): "(", ord(SHUT): ")"})


def substitutions(text):
    """The commands inside `$( )` and backticks, the inner ones first; around those, `$_` stands for what they print."""
    found = []

    def taken(m):
        if not m[1] and m[2] is not None:  # a group: its commands stay where they are
            return f" ; {m[2]} ; "
        found.append(m[2] or m[3] or "")
        return "$_"
    while INNER.search(text):
        text = INNER.sub(taken, text)
    return [t for t in dict.fromkeys(found) if t.strip()]


def assignments(words):
    """[(variable, a value that this simple command gives it, or None for one that cannot be read here)]."""
    found = []
    for w in words:
        m = re.match(r"([A-Za-z_]\w*)(?:\[[^\]]*\])?(\+?)=(.*)", w, re.S)
        if m and SUM not in m[3]:  # a number: a counter stays what it was
            plain = not re.search(r"[$`]", VARIABLE.sub("", m[3]))  # resolved() says whether its variables can be read
            found += [(m[1], m[3])] if not m[2] and (plain or not re.search(r"\$\(|`|\$$", m[3])) else []
            found += [] if plain and not m[2] else [(m[1], None)]
    words = bare(words)
    if words[:1] in (["for"], ["select"]) and len(words) > 1:
        items = words[3:] if words[2:3] == ["in"] else ["$@"]
        found += [(words[1], w) for w in items if not re.search(r"[$`]", w)]
        if any(re.search(r"[$`*?{~]|\.\.|^/", w) for w in items):
            found.append((words[1], None))
    elif words[:1] and words[0] in ("read", "mapfile", "readarray", "getopts", "unset"):
        found += [(w, None) for w in words[1:] if re.fullmatch(r"[A-Za-z_]\w*", w)]
    return found


def resolved(values, given):
    """`values` with the assignments `given`, in their order. A value made of variables is read when each of them has one
    value in the whole text and has it by then; else it stays as it is written, beside None for what cannot be read."""
    every, set_ = {n: list(v) for n, v in values.items()}, set(values)
    for name, value in given:
        every.setdefault(name, []).append(value)
    for name, value in given:
        names = {a or b for a, b in VARIABLE.findall(value or "")}
        if all(n in set_ and len(every[n]) == 1 and None not in values[n] for n in names):
            value = value and VARIABLE.sub(lambda m: next(iter(values[m[1] or m[2]])), value)
            values.setdefault(name, {})[value] = None
        else:
            values.setdefault(name, {}).update({value: None, None: None})
        set_.add(name)
    return values


def readings(words, values, seen):
    """`words` once for each combination of the values that its variables are given anywhere in the text. A variable stays
    as it is written for a value that cannot be read, where it is not set yet, and in a script that sets it itself."""
    names = [n for n in dict.fromkeys(a or b for w in words for a, b in VARIABLE.findall(w)) if n in values]
    choices = [values[n] if n in seen and not any(re.search(r"\s", w) and re.search(
        rf"\b{n}\+?=|\b(?:for|read)\b[^;\n]*\b{n}\b", w) for w in words) else [*values[n], None] for n in names]
    for choice in itertools.product(*choices):
        known = dict(zip(names, choice))

        def fill(m):
            value = known.get(m[1] or m[2])
            if value is None:
                return m[0].replace(QUOTED, "")
            return value if m[0].startswith(QUOTED) else "\0".join(value.split()) or "\0"
        read = []
        for w in words:
            w = VARIABLE.sub(fill, w).replace(QUOTED, "")
            read += [part for part in w.split("\0") if part] if "\0" in w else [w]
        yield read


def worst(text, values):
    """`text` with the longest value of each variable, for the rules on waits that read a whole loop."""
    def size(value):
        m = re.fullmatch(rf"({NUMBER})([smhd]?)", value)
        return (nap(*m.groups()) if m else 0, len(value.split()))
    longest = {n: max(v, key=size) for n, v in values.items() if None not in v}
    return VARIABLE.sub(lambda m: longest.get(m[1] or m[2], m[0].replace(QUOTED, "")), text)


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
            now.append(word.replace(LINE, "\n"))
    return [c for c in out + [now] if c]


def live(word):
    return bool(DATABASE.search(word)) and not SCRATCH.search(word)


def bare(words):
    """`words` without leading assignments, wrappers and the wrappers' options. A redirect before the command goes to its
    end, and one without a command gets `:`."""
    words, wrapped, late = list(words), False, []
    while words:
        first = words[0].rsplit("/", 1)[-1]
        if words[0] in (">", ">>", "<"):
            late += words[:2]
            words = words[2:]
        elif re.match(r"\w+=", words[0]) or first in WRAPPERS or (wrapped and re.match(r"-|\d+[smh]?$", first)):
            wrapped = True
            words = words[1:]
        else:
            break
    return (words or [":"]) + late if late else words


def database_reason(name, rest, cwd):
    """A command that writes to a live database, moves it away or puts another file in its place."""
    args, outs, _ = redirects(rest)
    plain = [w for w in args if not w.startswith("-")]
    if any(live(w) for w in outs):
        return NO_DB
    if not any(DATABASE.search(w) for w in args):
        return None
    edits = any(re.match(r"-[a-zA-Z]*i|--in-place", w) for w in args)
    keeps = any(re.match(r"-[a-zA-Z0-9]*[cklt]|--(?:stdout|keep|list|test)$", w) for w in args)
    if name == "sqlite3" and "-readonly" not in args and any(live(w) for w in args):
        if not any("mode=ro" in w for w in args) or any(
                live(w) and DB_WRITABLE.search(w) and (not re.search(r"\s", w) or DB_ATTACH.search(w)) for w in args):
            return NO_DB
    if name in ("rm", "mv", "truncate", "shred", "unlink", "tee") or (name in PACKERS and not keeps):
        return NO_DB if any(live(w) for w in args) else None
    if name in ("sed", "perl") and edits:  # a file's name ends there; an expression that names a database goes on
        return NO_DB if any(live(w) and re.search(DATABASE.pattern + r"(?:-wal|-shm|-journal)?\*?$", w) for w in args) else None
    if name == "dd":
        return NO_DB if any(w.startswith("of=") and live(w) for w in args) else None
    if name in COPIERS and plain:
        if live(plain[-1]) or live(args[-1]):
            return NO_DB
        if "." not in plain[-1].rstrip("/").rsplit("/", 1)[-1].strip("."):  # a folder: the file keeps its name there
            inside = [plain[-1].rstrip("/") + "/" + w.rsplit("/", 1)[-1] for w in plain[:-1] if re.search(DATABASE.pattern + "$", w)]
            return NO_DB if any(live(place(w, cwd) or w) for w in inside if "$" not in w) else None
    return None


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
            return text_reason(unmasked(" ".join(args[i + 1:i + 2])), background, cwd)
        if w == "-m":
            module, rest = (args[i + 1:i + 2] or [""])[0], args[i + 2:]
            return NO_DEPLOY if module == "tools.web" and rest[:1] and rest[0] in ("publish", "takedown", "gate") else None
        if not w.startswith("-"):
            return script_reason(w, args[i + 1:])
    return None


def script_reason(path, rest):
    name = path.rsplit("/", 1)[-1]
    if name == "vault.py":  # `run X -- CMD --help` is no question for help
        return None if rest[:1] and rest[0] in ("list", "--help", "-h") else NO_SECRET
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
    texts = [code, *re.split(r"(?=\bconnect\()", code)]
    for name, value in re.findall(r"\b(\w+)\s*=\s*(" + DB_NAME.replace("(", "(?:", 1) + r")\s*(?=[;\n#]|$)", code):
        texts += re.split(r"(?=\bconnect\()", re.sub(rf"(?<=[(,])\s*{name}\s*(?=[,)])", lambda m: value, code))
    if any("mode=ro" not in c and not SCRATCH.search(c) for t in texts for c in CONNECT.findall(t)) or \
            any(not SCRATCH.search(path) for t in texts for r in DB_WRITES for path in r.findall(t)):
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
    if re.search(r"\.exe$", name, re.I):  # a Windows program started from WSL answers to the rules of its name
        name = name[:-4].lower()
        if name in ("powershell", "pwsh", "cmd", "wsl") and CALL["agent"]:
            return NO_WINDOWS
    reason = secret_reason(name, words) or folder_reason(name, words, cwd) or database_reason(name, rest, cwd)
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
    if name == "cmdkey":
        return NO_SECRET
    if name.lower() == "tailscale" and "funnel" in rest:  # opens a port to the whole internet
        return NO_DEPLOY
    if name == "security" and rest[:1] and rest[0].startswith(("find-", "dump-", "export")):
        return NO_SECRET
    if name == "sleep" and not background and rest:
        m = re.match(rf"({NUMBER})([smhd]?)$", rest[0])
        if not m or nap(*m.groups()) >= LONG_SLEEP:  # a length that cannot be read (a variable, `infinity`) is no short one
            return NO_WAIT
    if name == "tail" and not background and any(re.match(r"-[a-zA-Z0-9]*[fF]|--follow", w) for w in rest):
        return NO_WAIT
    if name in SHELLS:
        flag = next((i for i, w in enumerate(rest) if re.match(r"-[a-zA-Z]*c$", w)), None)
        if flag is not None and flag + 1 < len(rest):
            return shell_reason(unmasked(rest[flag + 1]), background, cwd)
        return script_reason(rest[0], rest[1:]) if rest else None
    if name == "eval":
        return shell_reason(unmasked(" ".join(rest)), background, cwd)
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
    return bool(naps) and bool(re.search(r"(?:^|;)\s*(?:while|for)\b[^\n]*:(?:[^\n]*\bsleep\(|\s*\n(?:[ \t][^\n]*\n)*?[ \t][^\n]*\bsleep\()",
                                         code + "\n", re.M))


def feeds_shell(before, values):
    """Whether the heredoc after `before` is read by a shell: one that the last command starts, also in a text it hands on
    (`ssh host 'bash -s'`), one inside the group, the loop or the branch that ends there, or one that takes what the open
    `$(` or `<(` around it prints."""
    parts = split(before) or [[]]
    closed = before.rstrip().endswith(")") or parts[-1][:1] in (["fi"], ["done"], ["esac"], ["}"])
    for words in (read for part in (parts if closed else parts[-1:]) for read in readings(part, values, set())):
        args = redirects(words)[0]
        if any(w.rsplit("/", 1)[-1] in SHELLS for w in args):
            return True
        if (bare(words) or [""])[0].rsplit("/", 1)[-1] not in ("git", "gh") and any(
                re.search(r"\s", w) and any(bare(c)[0].rsplit("/", 1)[-1] in SHELLS for c in split(w) if bare(c)) for w in args):
            return True
    depth = 0
    for i in range(len(before) - 1, 0, -1):
        depth += {")": 1, "(": -1}.get(before[i], 0)
        if depth < 0:
            return before[:i].rstrip(" ")[-1:] in ("$", "<") and feeds_shell(before[:i].rstrip(" ")[:-1], values)
    return False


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
        return [p.split() for p in re.split(r"[;&|\n()]+", text.replace(LINE, "\n")) if p.strip()]


def shell_reason(text, background=False, cwd=None, given=None):
    """The rules for a shell text. `given`: the variables that the text around it sets, each with all its values."""
    cwd = CALL["cwd"] if cwd is None else cwd
    text, heredocs = scanned(text)
    lexed = split(re.sub(r"(?<==)(\"?)\$\(\s*mktemp\b[^()]*\)", r"\1/tmp/mktemp", text))
    given = given or {"TMPDIR": {"/tmp": None}}
    values, seen = resolved({n: dict(v) for n, v in given.items()}, [a for words in lexed for a in assignments(words)]), set(given)

    def walk(commands_, folders):
        """The folders that the text may be in after these commands."""
        known = set(given)
        for words in commands_:
            if any(w in ("cd", "pushd") or "$" in w for w in words[:3]):
                folders = list(dict.fromkeys(moved(r, f) for r in readings(words, values, known) for f in folders))
            known.update(n for n, _ in assignments(words))
        return folders

    for before, body, _, at in heredocs:
        shell = feeds_shell(before, values)
        python = re.search(r"python[\d.]*\b", before)
        for there in walk(split(text[:at] + " :")[:-1], [cwd]) if shell or python else []:
            reason = (shell_reason(body, background, there) if shell else None) or \
                (text_reason(body, background, there) if python else None)
            if reason:
                return reason
    inner = substitutions(text) + [t for _, body, runs, _ in heredocs if runs for t in substitutions(re.sub(r"\\.", "", body))]
    for part in dict.fromkeys(inner):
        reason = shell_reason(unmasked(part), background, cwd, values)
        if reason:
            return reason
    whole = worst(text.replace(LINE, "\n"), values)
    if re.search(r"(?:^|[;&|\n]\s*)(?:sudo\s+)?kill\s[^;&|\n]*(?:\$\(|`)\s*(?:pgrep|ps)\b", whole) or \
            re.search(r"\bpgrep\b[^;&\n]*\|\s*xargs\s+(?:-\S+\s+)*kill\b", whole):
        return NO_KILL
    if not background and re.search(r"(?:^|[;&|\n]\s*)(?:while|until)\b.*?\bdo\b.*?\bsleep\b", whole, re.S):
        return NO_WAIT
    if not background and loop_wait(whole):
        return NO_WAIT
    slept, before, folders, known = 0.0, [], [cwd], {}
    for words in lexed:
        key = (tuple(words), tuple(before), tuple(folders), tuple(n for n in values if n not in seen) if "$" in "".join(words) else ())
        if key not in known:  # the same command again is judged once
            nap_, after = 0.0, {}
            for read in readings(words, values, seen):
                plain = bare(read)
                for folder in folders:
                    reason = command_reason(read, background, folder)
                    if not reason and read and read[0].rsplit("/", 1)[-1] == "xargs" and plain and plain[0].rsplit("/", 1)[-1] in DELETERS:
                        reason = next(filter(None, (piped_delete(b, folder) for b in readings(before, values, seen))), None)
                    if reason:
                        return reason
                    after[moved(read, folder)] = True
                m = re.match(rf"({NUMBER})([smhd]?)$", plain[1]) if plain[:1] == ["sleep"] and len(plain) > 1 else None
                nap_ = max(nap_, nap(*m.groups()) if m else 0)
            known[key] = nap_, list(after)
        slept += known[key][0]
        if slept >= LONG_SLEEP and not background:  # several short sleeps in one command wait as long as one long one
            return NO_WAIT
        folders, before = known[key][1], words
        seen.update(n for n, _ in assignments(words))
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
    if tool in ("Edit", "Write", "NotebookEdit") and is_agent(event):
        if re.search(r"/\.claude/(hooks/|settings)", path) or BUDGET in path:
            return NO_GATES
        if foreign(path, CALL["cwd"] or None):
            return NO_FOLDER
    return None


def too_slow(*_):
    raise TimeoutError


def judged():
    try:
        return reason(json.load(sys.stdin))
    except TimeoutError:
        raise
    except Exception as e:  # fail closed: a gate that cannot read its input must not open
        return f"The guard could not read this call ({type(e).__name__}), so it is refused."


def main():
    signal.signal(signal.SIGALRM, too_slow)
    signal.setitimer(signal.ITIMER_REAL, TIME_LIMIT)
    try:
        why = judged()
        signal.setitimer(signal.ITIMER_REAL, 0)  # in here: the timer may fire until it is off
    except TimeoutError:
        why = NO_TIME
    if why:
        print(why, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
