#!/bin/sh
# Fetches the outside tools of a Linux machine (x86-64, WSL2 too) into ~/.local/gamelab-tools (or GAMELAB_TOOLS_DIR):
# Ghidra 12.1.4 (REA runs it) and 12.2 (opens the imported project), JDK 25, gh and Android's
# platform-tools (adb). Safe to run again: a second run changes nothing.
#
#   sh scripts/setup_linux.sh
#   sh scripts/setup_linux.sh --print   # what a run would fetch, and where it would put it; changes nothing
#
# Why: scripts/setup_machine.sh links the Mac builds of the tools drive, and Linux needs its own. It needs curl and python3,
# which Ubuntu has: no sudo, no unzip, no java. It changes that one folder and no shell profile; it prints the paths.
# scripts/rea_mcp.sh and tools.emu look there by themselves.
#
# Every archive is fetched and checked against the sha256 written here before the first one is unpacked, so a wrong hash
# unpacks nothing. A folder in a tool's place that this version did not make is moved to local-backup-<time>/, never deleted.
# A tool whose program is gone or not executable is installed again. To change a version, change its address, its sha256
# (from the source named beside it) and its folder.
set -eu

say() { printf '%s\n' "$*"; }
die() { say "error: $*" >&2; exit 1; }

print=
if [ "$*" = --print ]; then print=1; elif [ "$#" != 0 ]; then die "usage: sh scripts/setup_linux.sh [--print]"; fi
{ [ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ]; } || die "Linux on x86-64 only; a Mac uses scripts/setup_machine.sh"
for c in curl python3; do command -v "$c" >/dev/null || die "$c not found"; done

tools=${GAMELAB_TOOLS_DIR:-$HOME/.local/gamelab-tools}
[ -n "$print" ] || mkdir -p "$tools"
if [ -d "$tools" ]; then tools=$(cd "$tools" && pwd); fi  # --print makes no folder
tmp=  # made by the first fetch, beside the tools, so that the last step is a rename
trap '[ -z "$tmp" ] || rm -rf "$tmp"' EXIT
trap 'exit 1' HUP INT TERM
stamp=$(date +%Y%m%d-%H%M%S)
changed=0

# What a killed run left. The folder's name holds the number of the process that made it: one that still runs keeps it.
for d in "$tools"/.setup.*.*; do
    [ -z "$print" ] || break
    pid=${d#"$tools"/.setup.}
    pid=${pid%%.*}
    case $pid in ""|*[!0-9]*) continue ;; esac
    if [ -d "$d" ] && ! kill -0 "$pid" 2>/dev/null && [ ! -d "/proc/$pid" ]; then
        rm -rf "$d"
        say "removed $d (a run that was killed)"
        changed=1
    fi
done

# each_tool <step>: runs `<step> address sha256 folder program` for every tool
each_tool() {
    # Source of the hash: the release's own page, "SHA-256" in its text
    # (https://github.com/NationalSecurityAgency/ghidra/releases/tag/Ghidra_12.1.4_build).
    "$1" https://github.com/NationalSecurityAgency/ghidra/releases/download/Ghidra_12.1.4_build/ghidra_12.1.4_PUBLIC_20260921.zip \
        ddac49f903da9d5bac833e5cc79395098b9c33cfd3279be5f31bd00387d2d4db ghidra/ghidra_12.1.4_PUBLIC support/analyzeHeadless
    # Beside it, for the imported project, which 12.1.4 cannot open. Source of the hash: as above, on the page of
    # https://github.com/NationalSecurityAgency/ghidra/releases/tag/Ghidra_12.2_build.
    "$1" https://github.com/NationalSecurityAgency/ghidra/releases/download/Ghidra_12.2_build/ghidra_12.2_PUBLIC_20261016.zip \
        2c2cd776db3c1f6a097ba418922378ac3649cadd5e844a6f5f088ae628a7be67 ghidra/ghidra_12.2_PUBLIC support/analyzeHeadless
    # Eclipse Temurin. Source of the hash: the checksum file of the release, this address with .sha256.txt after it.
    "$1" https://github.com/adoptium/temurin25-binaries/releases/download/jdk-25.0.5.1%2B2/OpenJDK25U-jdk_x64_linux_hotspot_25.0.5.1_2.tar.gz \
        760f91b22c3efc9bd1b64ff950598231be82928cc807e30691a0e7a2995a62c0 java/jdk-25.0.5.1+2 bin/java
    # Source of the hash: gh_2.108.0_checksums.txt in the same release.
    "$1" https://github.com/cli/cli/releases/download/v2.108.0/gh_2.108.0_linux_amd64.tar.gz \
        09e70fd99387e52be0194131aafbac111d3404970ccc0a936f77654bba5f691e gh/gh_2.108.0_linux_amd64 bin/gh
    # Google gives NO sha256 for this one: the hash is that of the file fetched on 2026-12-31. The file had the SHA-1 that
    # Google's package list gives (https://dl.google.com/android/repository/repository2-3.xml, stable channel):
    # e1579b288a7ae4e9bc28dedec6a154d78b3c04ed.
    "$1" https://dl.google.com/android/repository/platform-tools_r37.0.3-linux.zip \
        214548146cadb2ca3508143d8a1d4be4c59de5bb837253e3ede89ed74cf450d1 platform-tools adb
}

program() { [ -f "$1" ] && [ -x "$1" ]; }
installed() { [ "$(cat "$tools/$2/.gamelab-sha256" 2>/dev/null || true)" = "$1" ] && program "$tools/$2/$3"; }

fetch() {
    if installed "$2" "$3" "$4"; then say "ok     $tools/$3"; return 0; fi
    if [ -n "$print" ]; then say "would fetch  $1 -> $tools/$3"; return 0; fi
    [ -n "$tmp" ] || tmp=$(mktemp -d "$tools/.setup.$$.XXXXXX")
    file=$tmp/${1##*/}
    say "fetch  $1"
    curl -fsSL --proto '=https' --retry 3 --retry-all-errors -o "$file" "$1" || die "could not fetch $1; nothing was unpacked"
    got=$(python3 -I -c '
import hashlib, sys
h = hashlib.sha256()
with open(sys.argv[1], "rb") as f:
    for block in iter(lambda: f.read(1 << 20), b""):
        h.update(block)
print(h.hexdigest())' "$file")
    [ "$got" = "$2" ] || die "wrong sha256 of ${1##*/}: $got, not $2; nothing was unpacked"
}

unpack() {
    if installed "$2" "$3" "$4"; then return 0; fi
    file=$tmp/${1##*/} out=$tmp/out top=${3##*/}
    mkdir "$out"
    # zipfile drops the permissions, the dates and the links, so they are set from the archive's own record. Ghidra compiles
    # a .sla file again that is older than its source. A link that leaves the tool's folder is refused; for a tar,
    # filter="data" refuses it.
    python3 -I -c '
import calendar, os, stat, sys, tarfile, zipfile
src, out, root = sys.argv[1], sys.argv[2], os.path.realpath(sys.argv[3])
links = {}
if src.endswith(".zip"):
    with zipfile.ZipFile(src) as z:
        for info in z.infolist():
            path, mode = z.extract(info, out), info.external_attr >> 16
            if stat.S_ISLNK(mode):
                links[path] = z.read(info).decode()
            elif not info.is_dir():
                if mode & 0o777:
                    os.chmod(path, mode & 0o777)
                year, month, day, *clock = info.date_time  # month and day are 0 in an entry without a date
                date = calendar.timegm((year, max(month, 1), max(day, 1), *clock))
                os.utime(path, (date, date))
    done = []
    for path, target in links.items():  # after the files, so that nothing is written through a link
        os.remove(path)
        os.symlink(target, path)
        done.append(path)
        if not all(os.path.realpath(p).startswith(root + os.sep) for p in done):  # a later link can turn an earlier one
            sys.exit(f"link out of the folder: {path} -> {target}")
else:
    with tarfile.open(src) as t:
        t.extractall(out, filter="data")' "$file" "$out" "$out/$top" || die "could not unpack ${1##*/}; nothing of it was installed"
    program "$out/$top/$4" || die "${1##*/} holds no $top/$4; nothing of it was installed"
    printf '%s\n' "$2" > "$out/$top/.gamelab-sha256"
    if [ -e "$tools/$3" ] || [ -L "$tools/$3" ]; then
        old=$tools/local-backup-$stamp/$3
        mkdir -p "$(dirname "$old")"
        mv "$tools/$3" "$old"
        say "moved  $tools/$3 -> $old"
    fi
    mkdir -p "$(dirname "$tools/$3")"
    mv "$out/$top" "$tools/$3"
    rm -rf "$out" "$file"
    say "set    $tools/$3"
    changed=1
}

each_tool fetch
if [ -n "$print" ]; then exit 0; fi
each_tool unpack

say
if [ "$changed" = 0 ]; then say "Nothing changed."; else say "Done."; fi
cat <<EOF
  Ghidra  $tools/ghidra/ghidra_12.1.4_PUBLIC/support/analyzeHeadless (for REA)
          $tools/ghidra/ghidra_12.2_PUBLIC/support/analyzeHeadless (for the imported project)
  Java    $tools/java/jdk-25.0.5.1+2/bin/java
  gh      $tools/gh/gh_2.108.0_linux_amd64/bin/gh
  adb     $tools/platform-tools/adb
rea_mcp.sh and tools.emu find theirs here. For gh, put its folder on PATH yourself. Check: scripts/rea_mcp.sh --print-env
EOF
