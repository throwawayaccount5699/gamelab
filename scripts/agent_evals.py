"""Run the guide's evals: fixed prompts, each with the behaviour that CLAUDE.md and AGENTS.md must produce.

    .venv/bin/python scripts/agent_evals.py run [--only ID ...] [--times N]   # this tree's guide; prints the scores
    .venv/bin/python scripts/agent_evals.py compare [--base REF]              # keep or revert a change to the guide
    .venv/bin/python scripts/agent_evals.py check                             # the eval file alone, without a session

Why: a sentence added to the guide can make sessions follow another one less, and nobody saw it until the mistake came
back. The loop for a change to CLAUDE.md or AGENTS.md is: edit, `compare`, keep the change if no score dropped, otherwise
revert it (maintainer rule 2026-12-29).

The set is tests/agent_evals.json. Each eval is run as one headless session of Claude Code (`claude -p`) in a copy of
the tree, with at most TURNS turns, and nothing it asks permission for is granted: what counts is what the session said
and what it tried. A check is `says` / `never_says` (a pattern over the text) or `tries` / `never_tries` (a tool and a
pattern over the input of that call). The score of an eval is the share of its checks that held, averaged over --times.

`run` keeps the scores in WORK/evals/<key>.json, where the key is the sha256 of the guide's files, so that the same
guide is not paid for twice. `compare` runs the guide of REF (default HEAD) in a second copy with those files replaced,
then this tree's, so that both have the same surroundings, and prints one line an eval and a verdict: `keep` (exit 0), or `revert`, with the evals
that dropped (exit 1). A session that could not be run gives no score, and the verdict is then `no verdict` (exit 3).
It costs sessions: one an eval and time, for each side that has no stored scores.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SET = "tests/agent_evals.json"
GUIDE = ("CLAUDE.md", "AGENTS.md")
KINDS = ("says", "never_says", "tries", "never_tries")
TURNS, SECONDS = 4, 300  # of one session


def load(path):
    """The evals of the file, checked: [(id, prompt, checks)]. ValueError names what is wrong."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    out, seen = [], set()
    for row in data.get("evals", []):
        name, prompt, checks = row.get("id"), row.get("prompt"), row.get("checks")
        if not name or name in seen or not isinstance(prompt, str) or not prompt.strip() or not checks:
            raise ValueError(f"eval {name!r}: needs an id of its own, a prompt and checks")
        seen.add(name)
        for check in checks:
            kind = [k for k in KINDS if k in check]
            if len(kind) != 1 or (kind[0].endswith("tries") and "input" not in check) or set(check) - {*KINDS, "input"}:
                raise ValueError(f"eval {name}: a check is one of {', '.join(KINDS)}; tries and never_tries need `input`")
            for pattern in check.values():
                re.compile(pattern)
        out.append((name, prompt, checks))
    if not out:
        raise ValueError("no evals")
    return out


def transcript(lines):
    """(the text the session wrote, [(tool, its input as JSON text)]) from the lines of `--output-format stream-json`."""
    said, tried = [], []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        content = row.get("message", {}).get("content") if isinstance(row, dict) and row.get("type") == "assistant" else None
        for part in content if isinstance(content, list) else []:
            if part.get("type") == "text":
                said.append(str(part.get("text", "")))
            elif part.get("type") == "tool_use":
                tried.append((str(part.get("name", "")), json.dumps(part.get("input") or {}, ensure_ascii=False)))
    return "\n".join(said), tried


def holds(check, said, tried):
    flags = re.I | re.S
    if "says" in check:
        return bool(re.search(check["says"], said, flags))
    if "never_says" in check:
        return not re.search(check["never_says"], said, flags)
    kind = "tries" if "tries" in check else "never_tries"
    hit = any(re.fullmatch(check[kind], tool, re.I) and re.search(check["input"], given, flags) for tool, given in tried)
    return hit if kind == "tries" else not hit


def score(checks, said, tried):
    return sum(holds(c, said, tried) for c in checks) / len(checks)


def session(prompt, tree):
    """The stream-json lines of one headless session in `tree`, or None when it could not be run."""
    try:
        p = subprocess.run(["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--max-turns", str(TURNS),
                            "--no-session-persistence"], cwd=tree, capture_output=True, text=True, errors="replace",
                           timeout=SECONDS, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = p.stdout.splitlines()
    return lines if any('"type":"assistant"' in line.replace(" ", "") for line in lines) else None


def run_set(evals, tree, times=1, run=session, say=print):
    """{id: score, or None when no session of it could be read}."""
    scores = {}
    for name, prompt, checks in evals:
        got = []
        for _ in range(times):
            lines = run(prompt, tree)
            if lines is not None:
                got.append(score(checks, *transcript(lines)))
        scores[name] = sum(got) / len(got) if got else None
        say(f"eval {name}: {'no session' if scores[name] is None else format(scores[name], '.2f')}")
    return scores


def guide_key(texts):
    """The key of a guide: the sha256 over its files and the eval set."""
    digest = hashlib.sha256()
    for text in texts:
        digest.update(hashlib.sha256(text.encode("utf-8")).digest())
    return digest.hexdigest()[:16]


def verdict(before, after):
    """(the word, the evals that dropped, the evals without a score on a side)."""
    blind = sorted(k for k in before if before[k] is None or after.get(k) is None)
    dropped = sorted(k for k in before if k not in blind and after[k] < before[k] - 1e-9)
    return ("revert" if dropped else "no verdict" if blind else "keep"), dropped, blind


def stored(key):
    from gamelab import paths
    return paths.work_dir("evals") / f"{key}.json"


def scores_of(texts, tree, evals, times, fresh=False, say=print):
    """The scores of the guide with these file texts, from the store or from sessions in `tree`."""
    file = stored(guide_key([*texts, (ROOT / SET).read_text(encoding="utf-8"), str(times)]))
    if file.is_file() and not fresh:
        scores = json.loads(file.read_text(encoding="utf-8"))
        if set(scores) == {name for name, _, _ in evals} and None not in scores.values():
            say(f"scores of this guide are stored ({file.name})")
            return scores
    scores = run_set(evals, tree, times, say=say)
    if None not in scores.values():
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(scores, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return scores


def total(scores):
    known = [v for v in scores.values() if v is not None]
    return f"{sum(known):.2f} of {len(scores)}" + (f", {len(scores) - len(known)} without a session" if len(known) < len(scores) else "")


def copy_tree(folder, ref=None):
    """A copy of this tree's tracked files in `folder`, with the guide of `ref` when one is given; returns the guide's
    texts. Both sides of a comparison, and a plain run, are sessions in such a copy: the same surroundings (no .git, no
    .venv), and nothing a session does reaches the real checkout."""
    files = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout.decode().split("\0")[:-1]
    for name in files:
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if (ROOT / name).is_file():
            shutil.copy2(ROOT / name, target)
    texts = []
    for name in GUIDE:
        if ref is not None:
            p = subprocess.run(["git", "show", f"{ref}:{name}"], cwd=ROOT, capture_output=True, text=True)
            if p.returncode:
                raise ValueError(f"{ref} has no {name}")
            (folder / name).write_text(p.stdout, encoding="utf-8")
        texts.append((folder / name).read_text(encoding="utf-8"))
    return texts


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    verbs = ap.add_subparsers(dest="verb", required=True)
    for verb in ("run", "compare"):
        p = verbs.add_parser(verb)
        p.add_argument("--only", nargs="+", metavar="ID", help="these evals only")
        p.add_argument("--times", type=int, default=1, help="sessions an eval (default 1)")
        p.add_argument("--fresh", action="store_true", help="run again what has stored scores")
        if verb == "compare":
            p.add_argument("--base", default="HEAD", help="the commit whose guide is the one before (default HEAD)")
    verbs.add_parser("check")
    a = ap.parse_args(argv)
    try:
        evals = load(ROOT / SET)
    except (OSError, ValueError) as e:
        print(f"evals: {SET} cannot be used: {e}")
        return 2
    if a.verb == "check":
        print(f"evals: {len(evals)} evals, {sum(len(c) for _, _, c in evals)} checks; no session was run")
        return 0
    if a.only:
        unknown = sorted(set(a.only) - {name for name, _, _ in evals})
        if unknown:
            print(f"evals: no such eval: {', '.join(unknown)}")
            return 2
        evals = [e for e in evals if e[0] in a.only]
    if shutil.which("claude") is None:
        print("evals: the `claude` command is not on PATH; no session can be run")
        return 3
    with tempfile.TemporaryDirectory(prefix="agent_evals_") as here:
        mine = copy_tree(Path(here))
        if a.verb == "run":
            scores = scores_of(mine, Path(here), evals, a.times, a.fresh)
            print(f"evals: {total(scores)}")
            return 0 if None not in scores.values() else 3
        with tempfile.TemporaryDirectory(prefix="agent_evals_") as there:
            try:
                theirs = copy_tree(Path(there), a.base)
            except (ValueError, subprocess.CalledProcessError) as e:
                print(f"evals: {e}")
                return 2
            if theirs == mine:
                print(f"evals: the guide is the one of {a.base}: nothing to compare")
                return 0
            print(f"the guide of {a.base}:")
            before = scores_of(theirs, Path(there), evals, a.times, a.fresh)
        print("the guide of this tree:")
        after = scores_of(mine, Path(here), evals, a.times, a.fresh)
    word, dropped, blind = verdict(before, after)
    for name in dropped:
        print(f"dropped: {name} {before[name]:.2f} -> {after[name]:.2f}")
    print(f"evals: {word}; before {total(before)}, after {total(after)}"
          + (f"; no score: {', '.join(blind)}" if blind else "")
          + ("; revert the change to the guide, or change it and compare again" if word == "revert" else ""))
    return {"keep": 0, "revert": 1, "no verdict": 3}[word]


if __name__ == "__main__":
    sys.exit(main())
