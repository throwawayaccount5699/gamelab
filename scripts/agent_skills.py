"""Install the skills that only one agent reads, at pinned commits, where Claude Code does not load them itself.

Why: a skill in `.claude/skills` or in a plugin shows its description to every session. These are read by one agent, from
`.claude/agent-skills/` (git-ignored: other people's work, under their own licences). A pinned commit is what was read
before it was installed; a newer one is read first and then pinned here.

    .venv/bin/python scripts/agent_skills.py            # install what is missing or at another commit
    .venv/bin/python scripts/agent_skills.py --check    # change nothing; exit 1 when something is missing
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TARGET = Path(__file__).resolve().parent.parent / ".claude" / "agent-skills"
GITHUB = "https://github.com/"
# name here: (repository, commit, folder in it)
PINS = {
    "tdd": ("mattpocock/skills", "558baad362af1352fb24c7998d758ba15ed8d581",
        "skills/engineering/tdd"),
    "diagnosing-bugs": ("mattpocock/skills", "558baad362af1352fb24c7998d758ba15ed8d581",
        "skills/engineering/diagnosing-bugs"),
    "code-review": ("mattpocock/skills", "558baad362af1352fb24c7998d758ba15ed8d581",
        "skills/engineering/code-review"),
    "hallmark": ("nutlope/hallmark", "04977e15f3dfd6ee4b74c887dac3eb52665d6c92",
        "skills/hallmark"),
    "unslop-ui": ("heydamir/unslop", "86c7e48a902b3ebab404a79489efdf16ae068773",
        "skills/unslop"),
    "hairline-create": ("lucasmarkes/hairline", "034f4bf9902c6adcf3cf39d82f85e6010cb4e094",
        "skills/hairline-create"),
    "hairline-adopt": ("lucasmarkes/hairline", "034f4bf9902c6adcf3cf39d82f85e6010cb4e094",
        "skills/hairline-adopt"),
}


def installed(name, target=None):
    mark = (target or TARGET) / name / ".pin"
    return mark.read_text(encoding="utf-8").strip() if mark.is_file() else None


def missing(target=None):
    return [n for n, (_, commit, _f) in PINS.items() if installed(n, target) != commit]


def fetch(repo, commit, folder):
    for args in (["init", "-q"], ["fetch", "-q", "--depth", "1", GITHUB + repo, commit], ["checkout", "-q", "FETCH_HEAD"]):
        subprocess.run(["git", "-C", str(folder), *args], check=True)


def install(names, target=None):
    target = target or TARGET
    for source in sorted({PINS[n][:2] for n in names}):
        with tempfile.TemporaryDirectory() as t:
            fetch(*source, t)
            for name in [n for n in names if PINS[n][:2] == source]:
                new = target / name
                if new.exists():
                    shutil.rmtree(new)
                shutil.copytree(Path(t) / PINS[name][2], new)
                for licence in Path(t).glob("LICENSE*"):
                    shutil.copy(licence, new / licence.name)
                (new / ".pin").write_text(PINS[name][1] + "\n", encoding="utf-8", newline="\n")


def main(argv):
    if argv not in ([], ["--check"]):
        print(__doc__)
        return 2
    todo = missing()
    if argv and todo:
        print("missing or at another commit: " + ", ".join(todo))
        return 1
    if todo:
        install(todo)
    print(f"agent skills: {len(PINS)} of {len(PINS)} at their pinned commits" + (f", {len(todo)} installed now" if todo else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
