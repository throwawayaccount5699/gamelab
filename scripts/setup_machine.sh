#!/bin/sh
# One-time setup of a Mac for this project, from the tools drive (ENV-1). Safe to run again: a
# second run changes nothing.
#
#   sh scripts/setup_machine.sh [--print] [TOOLS_DIR]
#
# TOOLS_DIR is the tools folder on the drive; without it GAMELAB_TOOLS_DIR, then the link ~/.local/gamelab-tools
# of an earlier run. The emulator apps are in GAMELAB_APPS_DIR, else in Applications beside the tools folder. --print prints
# every line it would act on and changes nothing.
#
# Why: a new Mac (Apple silicon, no Homebrew) has only uv and the Xcode command-line tools. Every other outside
# tool (Node for REA, JDK 25, Ghidra 12.1.4 and 12.2, gh, cpp2il, the npm cache holding rea-agents@6.8.0) lives on
# the drive in the tools folder; this script links $HOME to it. It changes only $HOME, the checkout and, through the MuMu linker, the drive's "Portable Data" (which copies a Mac's
# emulator data onto the drive when the drive has none yet). It installs no system software and never touches /Library.
# `uv sync` needs the network once per Mac (Python 3.12 and the wheels come from uv's cache in $HOME). A real file or
# folder where a link belongs is renamed to "<name>.local-backup-<timestamp>", never deleted (maintainer's choice,
# 2026-12-04); a real app in ~/Applications is kept as it is. Nothing here is a credential: run `gh auth
# login` yourself afterwards.
set -eu

repo=$(cd "$(dirname "$0")/.." && pwd)
stamp=$(date +%Y%m%d-%H%M%S)
changed=0

say() { printf '%s\n' "$*"; }
die() { say "error: $*" >&2; exit 1; }

usage() { say "usage: sh scripts/setup_machine.sh [--print] TOOLS_DIR (or set GAMELAB_TOOLS_DIR)" >&2; exit 1; }

print=0 tools=
for a in "$@"; do
    case $a in
        --print) print=1 ;;
        -*|"") usage ;;
        *) [ -z "$tools" ] || usage; tools=$a ;;
    esac
done
tools_link=$HOME/.local/gamelab-tools
tools=${tools:-${GAMELAB_TOOLS_DIR:-}}
if [ -z "$tools" ] && { [ -L "$tools_link" ] || [ -d "$tools_link" ]; }; then tools=$tools_link; fi
[ -n "$tools" ] || usage
[ -d "$tools" ] || die "tools folder $tools not found: plug in the tools drive, or name another folder"
tools=$(cd "$tools" && pwd -P)  # the folder itself, so that no link points at another link
apps=${GAMELAB_APPS_DIR:-$(dirname "$tools")/Applications}
if [ -d "$apps" ]; then apps=$(cd "$apps" && pwd -P); fi
[ "$(uname -s)" = Darwin ] || die "macOS only"
[ "$(uname -m)" = arm64 ] || die "the drive's tools are arm64 builds; this Mac is $(uname -m)"

# link <path in $HOME> <target on the drive>
link() {
    lpath=$1 target=$2
    if [ ! -e "$target" ]; then say "skip   $lpath (missing on the drive: $target)"; return 0; fi
    if [ -L "$lpath" ] && [ "$(readlink "$lpath")" = "$target" ]; then say "ok     $lpath"; return 0; fi
    if [ ! -L "$lpath" ] && [ "$lpath" -ef "$target" ]; then say "ok     $lpath (the folder itself)"; return 0; fi
    if [ "$print" = 1 ]; then
        if [ -e "$lpath" ] || [ -L "$lpath" ]; then say "would move  $lpath -> $lpath.local-backup-$stamp"; fi
        say "would link  $lpath -> $target"
        return 0
    fi
    mkdir -p "$(dirname "$lpath")"
    if [ -e "$lpath" ] || [ -L "$lpath" ]; then
        mv "$lpath" "$lpath.local-backup-$stamp"
        say "moved  $lpath -> $lpath.local-backup-$stamp"
    fi
    ln -s "$target" "$lpath"
    say "linked $lpath -> $target"
    changed=1
}

# link_app <name>: ~/Applications/<name> -> the drive's; a real app there is kept, never moved aside
link_app() {
    if [ -e "$HOME/Applications/$1" ] && [ ! -L "$HOME/Applications/$1" ]; then
        say "kept   $HOME/Applications/$1 (a real app)"
    else
        link "$HOME/Applications/$1" "$apps/$1"
    fi
}

newest() {  # highest version among the matches of a glob (sort -V: v22.23.4 after v22.9.0), or nothing
    ls -d "$@" 2>/dev/null | sort -V | tail -n 1
}

say "== tools from $tools"
node=$(newest "$tools"/node-v*-darwin-arm64)
jdk=$(newest "$tools"/java/jdk-25*.jdk)
link "$tools_link" "$tools"
link "$HOME/ghidra" "$tools/ghidra"
if [ -n "$node" ]; then
    link "$HOME/.local/node" "$node"
    for b in node npm npx; do link "$HOME/.local/bin/$b" "$node/bin/$b"; done
fi
for b in gh cpp2il; do link "$HOME/.local/bin/$b" "$tools/bin/$b"; done
# /usr/libexec/java_home (and so /usr/bin/java) finds JDKs in ~/Library/Java/JavaVirtualMachines.
if [ -n "$jdk" ]; then link "$HOME/Library/Java/JavaVirtualMachines/$(basename "$jdk")" "$jdk"; fi

say "== Claude Code memory for this project"
# Claude Code names a project's folder after its path, every character but letters and digits made '-'. The drive
# holds the memory of a main checkout; worktrees keep theirs per Mac.
mem=$HOME/.claude/projects/$(printf '%s' "$repo" | sed 's/[^A-Za-z0-9]/-/g')/memory
git_dir=$(git -C "$repo" rev-parse --path-format=absolute --git-dir 2>/dev/null || true)
if [ "$git_dir" != "$(git -C "$repo" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)" ]; then
    say "skip   memory of $repo (a worktree; the drive holds a main checkout's only)"
elif [ -L "$mem" ] && [ "$(readlink "$mem")" = "$tools/claude-memory" ]; then
    say "ok     $mem"
elif [ ! -d "$tools/claude-memory" ]; then
    say "skip   $mem (no claude-memory on the drive)"
elif [ -d "$mem" ] && [ ! -L "$mem" ] && [ -n "$(ls -A "$mem")" ] && ! diff -rq "$mem" "$tools/claude-memory" >/dev/null 2>&1; then
    say "kept   $mem: it differs from $tools/claude-memory; merge them by hand, then run this again"
else
    link "$mem" "$tools/claude-memory"
fi

say "== MuMuPlayer and AdbAutoPlayer from $apps"
link_app MuMuPlayer.app
link_app AdbAutoPlayer.app
linker="$apps/Link Portable Apps.command"
mumu="$HOME/Library/Application Support/com.netease.mumu.nemux"
if [ -L "$mumu" ]; then
    say "ok     emulator data already linked"
elif [ -f "$linker" ] && [ "$print" = 1 ]; then
    say "would run   $linker"
elif [ -f "$linker" ]; then
    # It ends waiting for Return; give it no input.
    bash "$linker" </dev/null || true
    changed=1
else
    say "skip   $linker not found"
fi

say "== repository $repo"
if [ "$print" = 1 ]; then
    say "would run   uv sync"
    say "would run   uv python install 3.11 (when it is missing)"
    if [ "$(git -C "$repo" config core.hooksPath || true)" != .githooks ]; then
        say "would set   core.hooksPath .githooks"
    else
        say "ok     core.hooksPath .githooks"
    fi
    say
    say "--print: nothing was changed."
    exit 0
fi
if ! (cd "$repo" && uv sync); then
    say "warn   uv sync failed (it needs the network once per Mac); run it again when online"
fi
# scripts/pr_gate.py compiles a second time under the oldest Python CI tests; uv keeps it beside the venv's own.
if (cd "$repo" && uv python find --no-python-downloads 3.11 >/dev/null 2>&1); then
    say "ok     Python 3.11 present (pr_gate.py)"
elif uv python install 3.11; then
    say "set    Python 3.11 installed (pr_gate.py)"
    changed=1
else
    say "warn   uv python install 3.11 failed (it needs the network once per Mac); pr_gate.py skips that step"
fi
if [ "$(git -C "$repo" config core.hooksPath || true)" != .githooks ]; then
    git -C "$repo" config core.hooksPath .githooks
    say "set    core.hooksPath .githooks"
    changed=1
else
    say "ok     core.hooksPath .githooks"
fi

say
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) say "note: add ~/.local/bin to PATH (in ~/.zshrc) for gh, node and npx" ;; esac
if [ "$changed" = 0 ]; then say "Nothing changed."; else say "Done."; fi
cat <<EOF

Left to do by hand (once per Mac):
  1. gh auth login            (GitHub.com, HTTPS, log in with a browser)
  2. gh auth setup-git        (git push/fetch use gh's login)
  3. To publish: the gamelab-ship keychain (docs/design.md, "External tools")
  4. Restart Claude Code, approve the 'rea' server, and check: binary_session {} lists Ghidra.
  Check REA's settings now: scripts/rea_mcp.sh --print-env
EOF
