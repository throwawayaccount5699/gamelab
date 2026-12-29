#!/bin/sh
# Starts the REA MCP server with the Ghidra settings from docs/design.md ("REA with Ghidra").
#
# Why: an agent's `mcpServers` entry can only pass fixed strings and ${VAR} expansions. The paths here differ per machine and per
# checkout, so they are worked out at start. Any variable already set in the environment wins over these
# defaults. Nothing here is a key or game data.
#
# Tools come from the tools drive first (GAMELAB_TOOLS_DIR, default the link ~/.local/gamelab-tools that
# scripts/setup_machine.sh makes, laid out by ENV-1:
# node-v*-darwin-arm64/, java/jdk-25*.jdk/, ghidra/ghidra_12.1.4_PUBLIC/, npm-cache/), then from this Mac's own
# installs. `--print-env` shows the settings and where each tool came from.
set -eu

tools=${GAMELAB_TOOLS_DIR:-$HOME/.local/gamelab-tools}

# afk-work/ sits beside the main checkout, also when this runs from a worktree (gamelab.paths.main_checkout).
common=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
if [ -n "$common" ]; then
    projects=$(dirname "$(dirname "$common")")
else
    projects=$(cd "$(dirname "$0")/../.." && pwd)
fi
work=${GAMELAB_WORK_DIR:-$projects/afk-work}

# Node (npx). Homebrew's node needs Homebrew's dylibs, so only official tarball builds are looked for.
# The highest version on the drive (sort -V: v22.23.4 after v22.9.0), as scripts/setup_machine.sh links.
node_dir= node_src=PATH
drive_node=$(ls -d "$tools"/node-v*-darwin-arm64 2>/dev/null | sort -V | tail -n 1)
for d in ${drive_node:+"$drive_node"} "$HOME"/.local/node; do
    if [ -x "$d/bin/node" ]; then
        node_dir=$d
        case $d in "$tools"/*) node_src=drive ;; *) node_src=local ;; esac
        break
    fi
done
if [ -n "$node_dir" ]; then PATH=$node_dir/bin:$PATH; fi

ghidra_src=environment
if [ -z "${GHIDRA_INSTALL_DIR:-}" ]; then
    # REA 6.8.0 runs Ghidra 12.1.x only (verified 12.1.4); 12.2 stays installed for the imported project.
    ghidra_src=none
    for d in "$tools"/ghidra/ghidra_12.1.4_PUBLIC "$tools"/ghidra/ghidra_12.1*_PUBLIC \
        "$HOME"/ghidra/ghidra_12.1.4_PUBLIC "$HOME"/ghidra/ghidra_12.1*_PUBLIC "$HOME"/ghidra; do
        if [ -x "$d/support/analyzeHeadless" ]; then
            GHIDRA_INSTALL_DIR=$d
            case $d in "$tools"/*) ghidra_src=drive ;; *) ghidra_src=local ;; esac
            break
        fi
    done
fi

java_src=environment
if [ -z "${JAVA_HOME:-}" ]; then
    java_src=none
    d=$(ls -d "$tools"/java/jdk-25*.jdk 2>/dev/null | sort -V | tail -n 1)/Contents/Home
    if [ -x "$d/bin/java" ]; then JAVA_HOME=$d java_src=drive; fi
    if [ -z "${JAVA_HOME:-}" ] && [ -x /usr/libexec/java_home ]; then
        JAVA_HOME=$(/usr/libexec/java_home -v 25 2>/dev/null || /usr/libexec/java_home 2>/dev/null || true)
        if [ -n "$JAVA_HOME" ]; then java_src=local; fi
    fi
fi

# npx keeps rea-agents in its cache; the drive's copy lets a new Mac start REA offline.
npm_src=environment
if [ -z "${npm_config_cache:-}" ]; then
    npm_src=default
    if [ -d "$tools/npm-cache" ]; then npm_config_cache=$tools/npm-cache npm_src=drive; export npm_config_cache; fi
fi

# IL2CPP method names applied before analysis (tools.rea_seeds writes the file). REA 6.8.0 reads no project-path
# setting, and Ghidra 12.1 cannot open the imported 12.2 project, so names come in this way.
seeds=$work/rea/UnityFramework.seeds
if [ -z "${REA_GHIDRA_SEED_FILE:-}" ] && [ -f "$seeds" ]; then
    REA_GHIDRA_SEED_FILE=$seeds
fi

export GHIDRA_INSTALL_DIR JAVA_HOME
if [ -n "${REA_GHIDRA_SEED_FILE:-}" ]; then export REA_GHIDRA_SEED_FILE; fi
export GHIDRA_HEADLESS_MAXMEM=${GHIDRA_HEADLESS_MAXMEM:-8G}
export REA_GHIDRA_STARTUP_TIMEOUT_MS=${REA_GHIDRA_STARTUP_TIMEOUT_MS:-86400000}
export REA_GHIDRA_DECOMPILE_TIMEOUT_SECONDS=${REA_GHIDRA_DECOMPILE_TIMEOUT_SECONDS:-120}
export npm_config_prefer_offline=true
export PATH

if [ "${1:-}" = "--print-env" ]; then
    env | grep -E '^(GHIDRA_|JAVA_HOME|REA_|npm_config_cache)' | sort
    echo "# tools dir: $tools ($( [ -d "$tools" ] && echo found || echo missing ))"
    echo "# node: $(command -v node || echo missing) ($node_src)"
    echo "# java: ${JAVA_HOME:-missing} ($java_src)"
    echo "# ghidra: ${GHIDRA_INSTALL_DIR:-missing} ($ghidra_src)"
    echo "# npm cache: ${npm_config_cache:-~/.npm} ($npm_src)"
    exit 0
fi
exec npx -y rea-agents@6.8.0 "${@:-mcp}"
