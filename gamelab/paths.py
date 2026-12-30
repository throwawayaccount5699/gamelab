"""Find the user's game and work folders, and refuse to write derived data inside the source tree.

Both folders default to siblings of the repository, whose own folder name is free, so a fresh clone needs no setup:

    projects/
    ├── gamelab/         this repository (code and docs only)
    ├── afk-game/        your builds: .apk, .ipa, the Windows install folder (read-only)
    └── afk-work/        everything the tools write

GAMELAB_GAME_DIR / GAMELAB_WORK_DIR override them for one machine, as GAMELAB_NOTES_DIR does for the notes folder below;
they are never committed.

The maintainer's private notes (findings, journal, leads, plans, reviews) are a git checkout of their own, the notes
folder (`scripts/notes.py where` prints it), because this repository holds no results (ENV-7). Nobody needs it to build
or test: without it `notes_dir()` is None. `scripts/notes.py` writes there.

"Beside the repository" means beside the session's own checkout, also from a temporary worktree inside it
(`.claude/worktrees/<name>`, AGENTS.md section 3), whose own sibling folders are not the game and work folders.

Every tool that writes output calls ensure_outside_repo() on its output path first. A path is refused when it, or
any parent of it, contains the `.analysis-root` marker (docs/data-policy.md). This is the run-time layer of the
data policy; the pre-commit hook and CI are the other two.
"""
import os
from pathlib import Path

MARKER = ".analysis-root"
GAME_DIR_ENV = "GAMELAB_GAME_DIR"
WORK_DIR_ENV = "GAMELAB_WORK_DIR"
NOTES_DIR_ENV = "GAMELAB_NOTES_DIR"
GAME_DIR_NAME = "afk-game"
WORK_DIR_NAME = "afk-work"
NOTES_DIR_NAME = "gamelab-notes"
REPO_ROOT = Path(__file__).resolve().parent.parent
BUILD_SUFFIXES = (".apk", ".ipa", ".xapk", ".apks")


class InsideRepoError(ValueError):
    pass


def repo_root_of(path):
    """Return the source-tree root containing `path`, or None."""
    p = Path(os.path.abspath(path))
    for candidate in (p, *p.parents):
        if (candidate / MARKER).is_file():
            return candidate
    return None


def ensure_outside_repo(path):
    """Return `path` resolved, or raise InsideRepoError if it lies inside the source tree."""
    resolved = Path(path).resolve()
    root = repo_root_of(resolved)
    if root is not None:
        raise InsideRepoError(
            f"refusing to write {resolved}: it is inside the source tree {root} "
            f"(docs/data-policy.md). Use a work folder outside the repository."
        )
    return resolved


def main_checkout(root=REPO_ROOT):
    """The checkout whose siblings are the game and work folders: the outermost folder at or above `root` that holds
    the `.analysis-root` marker. A session's temporary worktree sits inside its checkout (`.claude/worktrees/<name>`),
    so this is the session's own folder, however git stores the worktree (a separate git dir included: git itself
    does not record that checkout's path). A plain checkout, or a second checkout or worktree beside
    it, is its own."""
    root = Path(root)
    found = root
    for candidate in root.parents:
        if (candidate / MARKER).is_file():
            found = candidate
    return found


def _folder(env, name):
    value = os.environ.get(env)
    return (Path(value).expanduser() if value else main_checkout().parent / name).resolve()


def game_dir():
    """GAMELAB_GAME_DIR, else `afk-game/` beside the repository. It may not exist yet."""
    return _folder(GAME_DIR_ENV, GAME_DIR_NAME)


def work_dir(sub=None):
    """GAMELAB_WORK_DIR, else `afk-work/` beside the repository, checked to be outside the repo."""
    base = ensure_outside_repo(_folder(WORK_DIR_ENV, WORK_DIR_NAME))
    return ensure_outside_repo(base / sub) if sub else base


def notes_dir():
    """The notes folder (`scripts/notes.py where` prints it): GAMELAB_NOTES_DIR, else NOTES_DIR_NAME beside the
    repository; None when that folder does not exist. Raises InsideRepoError for the repository itself and for
    anything inside a source tree. The notes folder may hold the marker itself: a clone of the archive does, so only
    its parents are checked for one."""
    folder = _folder(NOTES_DIR_ENV, NOTES_DIR_NAME)
    if folder == main_checkout().resolve():
        raise InsideRepoError(f"refusing {folder} as the notes folder: it is this repository")
    ensure_outside_repo(folder.parent)
    return folder if folder.is_dir() else None


def hotupdate_work_dir(work=None):
    """`afk-work-hotupdate` beside the work folder: the decoded hot-update pack the client runs (LD-12), which the
    hosted engine needs to play the current game. It may not exist. `work` names the work folder explicitly
    (default: the one in use)."""
    return (Path(work) if work is not None else work_dir()).parent / "afk-work-hotupdate"


def where():
    """One line per folder saying which one is used and why, for tools to print."""
    lines = []
    for label, env, path in (("game", GAME_DIR_ENV, game_dir()), ("work", WORK_DIR_ENV, work_dir())):
        src = f"from {env}" if os.environ.get(env) else "beside the repository"
        missing = "" if path.exists() else "  (does not exist yet)"
        lines.append(f"{label} folder: {path} ({src}){missing}")
    notes = notes_dir()
    src = f"from {NOTES_DIR_ENV}" if os.environ.get(NOTES_DIR_ENV) else "beside the repository"
    lines.append(f"notes folder: {notes} ({src})" if notes else "notes folder: not available")
    return "\n".join(lines)


def default_builds():
    """The builds in the game folder: .apk/.ipa/.xapk files and sub-folders (a Windows install), sorted."""
    g = game_dir()
    if not g.is_dir():
        raise SystemExit(
            f"no builds given and the game folder {g} does not exist.\n"
            f"Create it beside the repository and put the .apk, .ipa and Windows install folder in it, "
            f"or set {GAME_DIR_ENV}."
        )
    builds = sorted(p for p in g.iterdir()
                    if not p.name.startswith(".") and (p.is_dir() or p.suffix.lower() in BUILD_SUFFIXES))
    if not builds:
        raise SystemExit(f"the game folder {g} holds no .apk, .ipa, .xapk or install folder yet")
    return builds
