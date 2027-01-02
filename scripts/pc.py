"""Drive the PC: simulation runs and gates inside its WSL distro, from the Mac over SSH or on the PC itself (ENV-8).

Why: the PC computes several times faster than the Mac, but the work done there by hand needed a new shell script
for every question. Each verb here is one such question. The PC's half is scripts/pc_remote.py, sent over and run
by this file; docs/second-machine.md holds the machine's setup and rules.

    .venv/bin/python scripts/pc.py init            # make the run folders on the PC; changes nothing that exists
    .venv/bin/python scripts/pc.py check [--link]  # is it there, what is free, which runs; --link times 4 MB each way
    .venv/bin/python scripts/pc.py threads [N]     # hold all of ours to N processors, live runs too; 0 lifts the cap
    .venv/bin/python scripts/pc.py code [--tree PATH]  # bring the PC the commit of a clean tree (default: this one)
    .venv/bin/python scripts/pc.py inputs [--push [--limit MB]] [--prune]   # the files a run reads, on both sides
    .venv/bin/python scripts/pc.py sweep [--scope gate|sim] [--local] [--root PATH ...]  # is a login token on the PC?
    .venv/bin/python scripts/pc.py start NAME [--decided TEXT --decided-on DATE] [--after RUN] -- MODULE [ARG...]
        # name files of the work folders as they are here: the run gets the same files of the PC
    .venv/bin/python scripts/pc.py look NAME | wait NAME [--every S] [--max S] | stop NAME | resume NAME
    .venv/bin/python scripts/pc.py live NAME [--every S] [--once] [--max S] [--tree PATH]  # its finished results, now
    .venv/bin/python scripts/pc.py fetch NAME [--tree PATH] [--partial]  # what the run wrote, verified and put in place
    .venv/bin/python scripts/pc.py spool NAME [--plan]       # its battles, into this machine's history store
    .venv/bin/python scripts/pc.py parity [--tree PATH]      # does the PC replay every recorded battle exactly?
    .venv/bin/python scripts/pc.py gate [--tree PATH] [--beside]  # scripts/pr_gate.py there, and its verdict
    .venv/bin/python scripts/pc.py test [--tree PATH] [--jobs N] [--max S] [--wait S] [-k E] [-m E] [-x] [PATH|ID...]
        # these tests of the tree as it is now, with what is not committed; no gate
    .venv/bin/python scripts/pc.py drop NAME [--keep|--withdraw]  # done with it; what it wrote goes to the PC's trash
    .venv/bin/python scripts/pc.py runs [--local]  # every run; --local: the ones not fetched, without asking the PC

`start` checks the rules R1 to R13 and R16 of docs/second-machine.md before anything is written, each with its own line.
What may run is MODULES. A search is the maintainer's decision: --decided holds their words and --decided-on the day.

Equality (R13). WORK/pc-runs/records/ says for one state of the code (state_key()) what was shown: `parity` writes
parity-<key>.json when tools.replay_all on the PC finds every recorded battle exact (the outcomes that the game's server
recorded are the second machine; this one plays none), and the fetch of a run started with --canary writes
<module>-<key>.json. This machine plays no battle: when a search that logs battles ends with exit 0, the PC's runner
plays REPLAYED of them again in a new process, and replay() reads what came out. --canary spool needs that before
anything is adopted; --canary overlap=FILE compares the run's file with FILE, the
same unit computed here, and adopts nothing; --canary twice is for a search that logs no battles: the runner plays the
whole unit a second time, and second_pass() reads whether every field came out the same. A canary is one unit
(one_unit()). A spool canary needs --decided like any other search. An overlap canary runs under the maintainer's
standing decision (OVERLAP_DECIDED), and its ticket says so, when not_covered() finds that FILE is this module's
finished result of the same unit with the same settings; otherwise, and with --unchecked, it needs --decided too. Its
battles are never merged. A canary that fails stays open: an overlap is compared again by the next `fetch`, `drop` ends
it. One whose battles came out differently is suspect and never passes.

A run that did not end with exit 0 is not fetched: `resume` it, or `fetch --partial` takes what it finished and closes
it, with exit 1.

Live results (ENV-12). `live` puts each finished result of a search in its place while the run goes on. It asks with a
verb that takes no lock and writes nothing there. Its only state is WORK/pc-runs/NAME/live.json: the sha256 of each file
by what became of it (`files`: placed here, `same`: was here already, `held`: another file is in its place), and beside
it live-placing.jsonl while a round places files: live_settle() ends a round that was killed. `fetch`
still brings and verifies everything; until then nothing is proven complete.

The gate. `gate` starts scripts/pr_gate.py --sim --base as a run gate-<n>, waits for it and fetches it; when the wait
is cut, `wait` and `fetch` do the rest. Its last line counts the tests against the ones collected here. MAC_LINES is
what a gate on the PC cannot show; the tests skipped there are in the run's skipped.txt.

The record of a gate. The fetch that closes a gate with exit 0 writes WORK/pc-runs/records/gate-<key>.json, so that the
same tree need not run there again; a gate that ends with a verdict and another code removes the record of its key,
while one that died or was stopped leaves it. The key (gate_key()) holds what decides the result: the tree and the base's tree,
not their commits, every input file of the scope by size and sha256, the gate's arguments and the scope. A tree with
changes has no key, because `gate` refuses it. A gate that may read files which this machine's manifest does not describe
(no_record()), one with --beside or --after, or while a run that is not fetched has written files on the PC, says so when
it starts: its pass writes nothing and leaves an older record alone, its failure removes the record like any other. With
--recorded it is refused before it begins. This machine's part, the skipped tests and MAC_LINES, is
never in a record: what it reads cannot be listed.

Tests of a worker (ENV-12). `test` sends the tree as it is, uncommitted files too, as a commit that no branch holds
(snapshot()), to a second root on the PC, and runs the chosen tests there with scripts/pytest_parts.py. That root holds
code and no work folder, so a test on game data skips there as it does in CI, and no run, lock or file of the run root is
touched. The call waits for the end. It is no evidence: it writes no record, and scripts/gate.py stays the gate.

Streams (ENV-9). A capture stream (*_up.bin, *_dn.bin) holds login tokens, so it never leaves this machine as it is: what
travels is what tools.clean_streams makes of it. mac_manifest() has the size and sha256 of those bytes and Inputs.pack()
sends them, so every comparison and gate_key() are about the files as the PC has them. WORK/pc-sync/clean-cache.json
keeps the result for each sha256 of a full file. While one stream of the scope cannot be cleaned, nothing that compares
the inputs goes on (R15), nor while a file or link of another name holds a stream that may not travel as it is. `sweep`
searches what travels for the tokens, then the whole run root of the PC, and each --root there, for full captures; an
archive it cannot look into counts too. It only reads.

Record formations (ENV-13). A stage search there reads the stored formations from the file of tools.record_file, for the
store never travels. `inputs --push` brings the file in line with the store before it compares what to send, and a start
of a row in FORMATION_ROWS, or of the floor ladder with --records, is refused while the file is not what the store gives (R16). A machine without the store does
neither.

On the PC itself. A config with `"here": true` needs no `ssh`, `distro` or `user`: `Here` starts the same helper on this
machine. "The PC" is then the run root and "this machine" the project beside it, and results still come home through
`fetch` and `spool` alone, so a run root that is, holds or lies in a folder of the project is refused. A run is started as
a unit of the user's systemd, which a restart of the program that asked for it does not end; without one it gets a session
of its own.

Config, WORK/pc-sync/pc.json (GAMELAB_PC_CONFIG names another file): `here`, or `ssh` (the destination), `distro`, `user`;
`wsl_root` (the run root inside WSL, absolute), and optionally `wsl_python`, `uv` and `tests_root` (the root of `test`,
default `<wsl_root>-tests`). Other keys are ignored. With a cap on the processors (`threads`), `wsl_python` is
`<wsl_root>/staging/capped-python`, which every python of ours on the PC is then started through.

The transport over SSH. Every call is `ssh <ssh> wsl.exe -d <distro> -u <user> --cd / -- <command>` with its data on standard
input, because a command line has a length limit and two shells' quoting: only the config's values, checked against
VALUE, go on it. A missing helper is installed once through `bash -s` and the call repeated.

Exit codes: 0 done; 1 a run did not end with exit 0, or a count is not full (a file held, broken, not verified or not
allowed to leave the PC, the tree is not at the run's code, a battle or a field differs, a line of the gate fails or a
test is missing, or `sweep` found something or could not read it); 2 bad use, or no usable config; 3 the PC did not
answer, or the helper failed; 4 refused by a rule or by `gate --recorded`;
5 busy (a run is queued, live or not fetched, or another start, push, prune or drop is at work there); 6 out of step
(a tree with changes, a run tree that cannot be used, inputs that differ, a stream that cannot be cleaned, no record
that the machines agree). `look` and `wait`: 10 running or queued, 11 ended with another code than 0, 12 no exit code
(died or stopped); `gate` and the fetch of a gate also say 12.
Every printed line goes through scrub(): not the ssh destination or a part of it, nor the PC's root or home path. The
detail of a failure goes to WORK/logs/pc-*.log, scrubbed too.
"""
import argparse
import base64
import contextlib
import datetime
import difflib
import fcntl
import functools
import gzip
import hashlib
import io
import json
import math
import os
import posixpath
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import xml.etree.ElementTree as ElementTree
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import pc_remote  # noqa: E402
import q  # noqa: E402
from gamelab import accounts, paths  # noqa: E402
from gamelab.learn import rank  # noqa: E402
from gamelab.server import codec  # noqa: E402
from tools import clean_streams  # noqa: E402

CONFIG_ENV = "GAMELAB_PC_CONFIG"
REQUIRED = ("ssh", "distro", "user", "wsl_root")
REQUIRED_HERE = ("wsl_root",)
DEFAULTS = {"wsl_python": "python3", "uv": "~/.local/bin/uv"}
OPTIONAL = ("tests_root",)
VALUE = re.compile(r"(?!-)[A-Za-z0-9_.@/~-]+")  # no leading dash: ssh and wsl.exe would read an option
NO_RESUME = "do not resume it: a half-written result may lie where a run takes it for a saved one"
# What to do with a run that was ended while something was wrong below the run root.
AFTERWARDS = "take what is wrong away, then fetch {0} --partial, or drop {0}; " + NO_RESUME
# The same for a run whose record cannot be read: pc_remote.mend() writes it again. `--keep`: a drop asks without it when
# `live` has placed files. {1}: what comes first.
UNREADABLE = ("leave the record as it is; {1}then `drop {0} --keep` ends the run and moves its files to the trash of the run "
              "root; to have what it finished, `fetch {0} --partial` before that (exit 1, as for every part; not for a canary); "
              + NO_RESUME)
# {0}: the group's number. The leader of a run that waits behind another one ignores INT.
END_GROUP = "`kill -INT -- -{0}`, and when it is still live after 10 s, as a queued run is, `kill -KILL -- -{0}`"
ROOT_OPTION = "gamelab_root"  # a `-X` option that python itself ignores: see capped()
HELPER = ROOT / "scripts" / "pc_remote.py"
RECORD = re.compile(r"runs/[^/]+/attempt-\d+\.json")
UNSEEN = (".venv", ".git")  # folders that leads_out() and project_folders() do not look into
MARK = b"@@pc "
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15",
       "-o", "ServerAliveCountMax=3"]
CALL_TIMEOUT = 60
LINK_TIMEOUT = 300  # 4 MB took about a minute at the slowest rate measured
CODE_TIMEOUT = 600  # a bundle of a whole main took about 13 s; a first `uv sync` may have to download
LINK_BYTES = 4 * 1000 * 1000
SLOWEST = 50_000  # bytes a second, under the slowest rate read: how long an upload may take
COMPARE_TIMEOUT = 600  # the first comparison reads every file of the scope on the PC
PART = 8 * 1000 * 1000  # of file sizes in one push call: a push that is cut loses one part at most
LIMIT_MB = 200  # far over an ordinary change: more means that the comparison is wrong
TAILSCALE_APP = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"

# What a run reads, relative to the folder that holds afk-work; a folder stands for everything below it. From the
# archives of docs/second-machine.md, "Files: single archives with checksums" (the files that tools.replay_all and
# stage_pngs opened, and the paths the other simulation tools name). pc_remote.allowed() has the last word.
LANG = "android/device-files/files-data/Config/AutoGenConfigBytes/LanguageDbEN.bytes"  # gamelab.names.LANG_FILE
SIM_INPUTS = (
    "afk-work/igame", "afk-work-hotupdate/igame", "afk-work/igame-hotupdate-*/Pb", "afk-work/packs/*/igame",
    "afk-work/protos", "afk-work/captures/streams", "afk-work/records/sessions", "afk-work/modes", "afk-work/ladder",
    "afk-work/arena", "afk-work/learn/examples", "afk-work/learn/orders", "afk-work/stage_lines.json",
    *(f"{w}/{p}" for w in pc_remote.WORK_FOLDERS
      for p in ("lineup", "hero_names.json", "artifact_names.json", LANG, "keys")),
    "afk-work/packs/*/keys", "afk-work-hotupdate/hotfix", "afk-work/packs/*/hotfix")
# The reports of tools.frontier are read by the gate's tests; the one row that reads some of them names those itself
# (`inputs`): a report must not hold a start.
# test-captures.json tells the tests which recorded captures they play (tests/real_captures.py); without it they skip there.
GATE_INPUTS = (*SIM_INPUTS, *(f"{w}/frontier" for w in pc_remote.WORK_FOLDERS), "afk-work/test-captures.json")
SCOPES = {"sim": SIM_INPUTS, "gate": GATE_INPUTS}
# The words and the day of a ticket whose overlap canary was started without --decided (R1).
OVERLAP_DECIDED = "standing decision: overlap canaries need no words (R1)", "any day"
# not_covered(): the options that change neither the size nor the content of the work, and where a result file has the
# others. An option in none of these, or one that not_covered() does not name, is one that it cannot judge.
FREE = {"tools.stage_pngs": ("--workers", "--history", "--min-wins", "--rerun"),
        "tools.lineup": ("--workers", "--history", "--json"), "tools.raid": ("--workers", "--redo", "--out-dir")}
LINEUP_FIELDS = {f"--{f.replace('_', '-')}": f for f in (
    "extra", "seeds", "phase1_seeds", "top", "size", "place_when", "place", "place_search", "place_top", "place_moves",
    "pet_search", "pet_top", "artifacts", "ults")}
RAID_FIELDS = {f"--{f.replace('_', '-')}": f for f in ("screen", "link_screen", "top", "place_max", "final")}
ACCOUNT = ("--acct", "--uid")
JUDGED = {"tools.stage_pngs": (*LINEUP_FIELDS, *ACCOUNT, "--effort", "--score", "--pool", "--seed-from", "--seed-max",
                               "--buff-date", "--captures", "--search-order", "--search-budget", "--search-further",
                               "--lower-formations", "--ended-hires"),
          "tools.raid": (*RAID_FIELDS, *ACCOUNT, "--seeds", "--floors", "--date", "--pool", "--artifacts")}
JUDGED["tools.lineup"] = (*(o for o in JUDGED["tools.stage_pngs"] if o != "--captures"), "--stage", "--battle",
                          "--battle-kind", "--battle-field", "--std-level")
# The files that not_covered() has the defaults and the seeds from.
DEFAULTS_FROM = ("tools/accounts.py", "tools/lineup.py", "tools/lineup_seeds.py", "tools/raid.py", "tools/stage_pngs.py",
                 "gamelab/sim/rng.py", "gamelab/learn/budget.py", "gamelab/learn/rank.py")
# Every key of a result's `inputs` that not_covered() knows; one more is a setting of a kind it cannot judge.
SHARED_INPUTS = {"captures", "ults", "seeds", "size", "seed_list", "key", "battle", "pets", "pack_hash", "account", "engine", "confirmed"}
LINEUP_INPUTS = {*SHARED_INPUTS, *LINEUP_FIELDS.values(), "stages", "effort", "fit_minutes", "what_if", "records", "score",
                 "pool", "battle_field", "buff", "regular_line", "template_hash", "cost", "search_order", "search_budget",
                 "search_further", "ended_hires"}

# What may run on the PC. `adopt`: where its results go; `machine`: the fields of a result that name the machine, not
# the battle; `canary`: how the first unit is checked, `spool` by the PC's own replay, `overlap` against the same unit
# from this machine, `twice` by a second pass on the PC; `pack`: "hot" when the run is told to play the hot-update
# pack, None when the module chooses by itself. `inputs`: what the row reads beside SIM_INPUTS; `replace`: results with
# a fixed name, which take the place of the file that was here when the run began; `alone`: no other run's results may
# wait on the PC; `logs`: False when it logs no battles that the PC could play again; `shows`: the rows whose record
# this check makes, each with the climbs that must be equal; `code`: files that the row's record is tied to beside the
# three digests, which do not cover them. A row of one subcommand is named "MODULE SUBCOMMAND"
# (row_of()). A module gets a row after its source was read for what it connects to, writes and logs, and which pack it
# plays with GAMELAB_WORK_DIR unset and on the hot-update folder.
LINEUP = {"kind": "search", "pack": "hot", "canary": ("spool", "overlap"), "adopt": ("afk-work*/lineup/*.json", "afk-work*/modes/*/*.json"),
          "machine": ("inputs/captures", "inputs/cost", "inputs/confirmed")}
MODULES = {
    "tools.replay_all": {"kind": "check", "pack": None, "canary": (), "adopt": (), "machine": ()},
    "tools.verdict check": {"kind": "check", "pack": None, "canary": (), "adopt": (), "machine": ()},
    "tools.stage_pngs": LINEUP,
    "tools.lineup": LINEUP,
    "tools.raid": {"kind": "search", "pack": "hot", "canary": ("overlap",), "adopt": ("afk-work*/modes/**/*.json",),
                   "machine": ("inputs/captures",)},
    "tools.packdiff": {"kind": "check", "pack": None, "canary": (), "machine": (),
                       "adopt": ("afk-work/packscope/compare/*/report.json",)},
    "tools.frontier rank": {
        "kind": "search", "pack": "hot", "canary": ("twice",), "machine": ("run_at",), "alone": True,
        "logs": False, "adopt": ("afk-work*/frontier/*/rank-*.json", "afk-work*/frontier/*/rank.json"),
        "replace": tuple(f"afk-work*/frontier/*/{f}.json" for f in ("rank-levers", "rank", "rank-baseline")),
        "inputs": tuple(f"{pc_remote.HOT}/frontier/*/{f}.json" for f in ("rank-" + 4 * "[0-9a-f]" + "*", "rank-levers",
                                                                       "closeness"))},
    "tools.modes dura": {"kind": "search", "pack": "hot", "canary": ("spool",), "adopt": ("afk-work*/modes/**/*.json",),
                         "machine": ("inputs/captures", "inputs/cost", "inputs/confirmed"), "replace": ("afk-work*/modes/*/dura-*.json",)},
    "tools.modes dream-realm": {"kind": "search", "pack": "hot", "canary": (), "machine": (), "logs": False,
                                "adopt": ("afk-work*/modes/**/*.json", "afk-work*/studies/**/*.json"),
                                "code": ("tools/charms.py", "tools/modes.py", "tools/score_pool.py", "tools/team_split.py",
                                         "gamelab/learn/order.py", "gamelab/learn/ridge.py")},
    "tools.modes legend-trial": {
        "kind": "search", "pack": "hot", "canary": ("spool",), "adopt": ("afk-work*/modes/**/*.json",),
        "machine": ("inputs/captures", "inputs/cost", "inputs/confirmed"), "replace": ("afk-work*/modes/*/legend-trial-*.json",)},
    "tools.modes dream-hunt": {"kind": "search", "pack": "hot", "canary": (), "machine": (), "logs": False,
                               "adopt": ("afk-work*/modes/**/*.json", "afk-work*/modes/**/*.teams.jsonl"),
                               "inputs": ("afk-work/learn/briefs",),
                               "code": ("tools/modes.py", "tools/score_pool.py", "tools/team_split.py")},
    "tools.primal climb": {"kind": "search", "pack": "hot", "canary": (), "machine": (), "logs": False,
                           "adopt": ("afk-work*/modes/**/*.json",),
                           "code": ("tools/primal.py", "tools/primal_starts.py", "tools/modes.py", "tools/score_pool.py",
                                    "tools/team_split.py", "gamelab/learn/order.py", "gamelab/learn/ridge.py")},
    "tools.floor_teams": {"kind": "search", "pack": "hot", "canary": ("twice",), "logs": False, "machine": ("inputs/captures",),
                          "adopt": ("afk-work*/modes/**/*.json",), "replace": ("afk-work*/modes/**/floor-teams-*.json",),
                          "code": ("tools/floor_teams.py", "tools/lineup_seeds.py", "tools/modes.py", "tools/winprob.py")},
    "tools.score_pool": {"kind": "check", "pack": None, "canary": (), "machine": (), "adopt": (),
                         "inputs": ("afk-work/learn/briefs",),
                         "shows": {"tools.primal climb": ("primal",),
                                   "tools.modes dream-hunt": ("dream-hunt",),
                                   "tools.modes dream-realm": ("dream-realm", "charms")}}}
FORMATION_ROWS = ("tools.stage_pngs", "tools.lineup", "tools.floor_teams")  # the rows that read the stored record formations (R16)
FLOOR_ROWS = ("tools.modes dura", "tools.modes legend-trial")  # the floor ladder; with --records it reads them too
# Why a subcommand of a module with named rows has none; "" is any other.
NO_ROW = {"tools.frontier": {
    **dict.fromkeys(("report", "levers", "check"), "plays nothing: run it on this machine"),
    "closeness": "reads the history store, which the PC does not have",
    "": "has no row in the table of what may run on the PC"},
    "tools.modes": {"fetch": "talks to the game's servers: run it on this machine",
                    "": "has no row in the table of what may run on the PC"},
    "tools.primal": {"": "has no row in the table of what may run on the PC: only `climb` has"},
    "tools.verdict": {**dict.fromkeys(("list", "levels"), "plays nothing: run it on this machine"),
                      "play": "is the child of `tools.verdict check --play`: start that",
                      "": "has no row in the table of what may run on the PC"}}
ON_PC = "--on-pc"  # the option of scripts/pr_gate.py that leaves the personal check's private list for the Mac
# What of a pull request's checks only this machine can show: the PC has neither the keys nor the private list.
GATE_ARGUMENTS = ["--sim", "--base", ON_PC]  # of scripts/pr_gate.py on the PC; a part of gate_key()
MAC_LINES = ("the data check with every key", "the personal check with the private list", "the report lines")
RULED = ("--plan", "--min-wins", "--buff-date", "--acct", "--out-dir", "--battle", "--fit",
         "--date", "--floors", "--stage", "--search-order")  # options that a rule reads
RANK_NUMBERS = ("--held-out", "--blockers", "--horizon", "--seeds", "--max-formations", "--min-wins", "--season")
RANK_OPTIONS = (*RANK_NUMBERS, *ACCOUNT, "--when", "--lever", "--baseline", "--hero-levers", "--include-saving", "--verbose",
                "--plan", "--show", "--json", "--results", "--account-from")  # all that tools.frontier rank takes
DURA_OPTIONS = (*ACCOUNT, "--state", "--account-from", "--date", "--utc-offset", "--tower", "--from-floor", "--to-floor",
                "--extra", "--show", "--carry", "--searches", "--records")  # all that tools.modes dura takes before the `--`
LEGEND_OPTIONS = (*ACCOUNT, "--state", "--account-from", "--date", "--tower", "--from-floor", "--to-floor", "--extra", "--show",
                  "--carry", "--searches", "--records")  # those of tools.modes legend-trial before the `--`, without --report
FLOOR_TEAMS_MODES = ("legend-trial", "dura")
FLOOR_TEAMS_OPTIONS = (*ACCOUNT, "--account-from", "--date", "--tower", "--floors", "--seeds", "--fresh", "--plan",
                       "--verify", "--out-dir")  # all that tools.floor_teams takes
HUNT_OPTIONS = (*ACCOUNT, *(f"--{o}" for o in (
    "state", "account-from", "date", "show", "teams", "bench", "artifacts", "seeds", "seed", "budget", "attempts", "validate",
    "climb", "moves", "out", "workers", "back-test", "converge", "starts", "library", "patience", "field-budget",
    "bench-heroes")))  # all that tools.modes dream-hunt takes
# What tools.modes dura and legend-trial may pass on to tools.lineup, behind the `--`: how much is searched, never what is played or for whom.
SIZE_OPTIONS = ("--workers", "--seeds", "--phase1-seeds", "--top", "--effort", "--fit", "--place-when", "--place",
                "--place-search", "--place-top", "--place-moves", "--pet-search", "--pet-top",
                "--search-order", "--search-budget", "--search-further")
DREAM_OPTIONS = (*ACCOUNT, *(f"--{o}" for o in (
    "state", "account-from", "date", "boss-group", "level", "std-level", "extra", "show", "search", "teams", "examples",
    "examples-file", "bench", "artifacts", "seeds", "seed", "fresh", "budget", "moves", "order", "validate", "out",
    "workers", "back-test")))  # all that tools.modes dream-realm takes
PRIMAL_OPTIONS = (*ACCOUNT, *(f"--{o}" for o in (
    "state", "account-from", "boss", "date", "pool-share", "hp-left", "start", "budget", "seeds", "seed", "bench",
    "bench-heroes", "artifacts", "moves", "order", "validate", "attempts", "no-pet-pass", "out", "workers")))  # all that it takes
TO_ROOT = "../../../../"  # from a run tree, the current folder of a run, to the folder that holds the work folders
MAX_LOAD = 8
MIN_DISK, MIN_MEMORY = 20 * 10**9, 12 * 10**9
START_WAIT = 30  # seconds for the runner to show up
# Seconds before the first looks for the runner, then START_EVERY between two. A runner is there within a tenth of a
# second when the PC is near; one fixed half second was 240 s of the 2,160 s of tests/test_pc.py (MEASURED, 476 starts).
START_FIRST, START_EVERY = (0.05, 0.1, 0.2), 0.5
LIVE_EVERY = 90  # seconds between two rounds of `live`
GATE_EVERY = 30  # seconds between two looks at a gate, which takes about half an hour
REPLAYED = 32  # battles of a run that the PC plays again in a new process
TEST_MAX, TEST_WAIT = 900, 120  # seconds that the tests may take, and that a call waits for room
TEST_BUNDLE = 20 * 1000 * 1000  # bytes of a snapshot; the whole history is far smaller
TEST_FOLDERS = ("gamelab", "tools", "tests", "scripts", "docs")  # where a file that HEAD has not may lie
NAMED = 20  # names on one printed line
TEST_COUNT = re.compile(r"^tests: (\d+) passed, (\d+) skipped, (\d+) failed of (\d+) in \d+ parts, (\d+) at a time, .*$",
                        re.M)
SNAPSHOT_BY = {f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER") for what, value in (
    ("NAME", "snapshot"), ("EMAIL", "snapshot@example.com"), ("DATE", "946684800 +0000"))}  # same content, same id
SECOND_WORKERS = 5  # of the second pass of --canary twice, or one less: another split of the battles than the first one's
KEPT = ("spool", "twice")  # the canaries whose results are adopted when they pass
LOOK_CODE = {"queued": 10, "running": 10, "died": 12, "stopped": 12}


class PcError(Exception):
    """One line for the user, the exit code, and the detail for the log."""

    def __init__(self, line, code=3, detail=""):
        super().__init__(line)
        self.code, self.detail = code, detail


class Busy(PcError):
    """Another `live` of the run holds live_lock()."""


class Damaged(PcError):
    """What arrived is not what was sent."""


def load_config(stop=False):
    """With `stop` a run root in a folder of the project is no refusal but the config's `fault`: a link that somebody made
    in the project may be the cause, and the run has to end all the same."""
    path = Path(os.environ.get(CONFIG_ENV) or paths.work_dir("pc-sync") / "pc.json")
    hint = f"({CONFIG_ENV} names another file)"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise PcError(f"no PC config: pc-sync/pc.json is not in the work folder {hint}", 2) from None
    except (OSError, ValueError):
        raise PcError(f"the PC config cannot be read as JSON {hint}", 2) from None
    if not isinstance(raw, dict):
        raise PcError(f"the PC config is not a JSON object {hint}", 2)
    here = raw.get("here", False)
    if not isinstance(here, bool):
        raise PcError("the PC config's `here` is not true or false", 2)
    if here and "ssh" in raw:
        raise PcError("the PC config has both `here` and `ssh`: `here` is for the PC itself, `ssh` for another machine", 2)
    required = REQUIRED_HERE if here else REQUIRED
    config = {**DEFAULTS, **{k: raw[k] for k in (*required, *DEFAULTS, *OPTIONAL) if k in raw}}
    for key in required:
        if key not in config:
            raise PcError(f"the PC config has no `{key}`", 2)
    texts(config)
    if not config["wsl_root"].startswith("/"):
        raise PcError("the PC config's `wsl_root` is not an absolute path", 2)
    if here:
        resolve_here(config)
        texts(config)
    run, tests = (Path(posixpath.normpath(p)) for p in (config["wsl_root"], tests_root(config)))
    if not tests.is_absolute() or run == tests or run in tests.parents or tests in run.parents:
        raise PcError("the PC config's `tests_root` is not absolute, or is `wsl_root`, inside it or around it", 2)
    if here:
        config["here"] = True
        try:
            away_from_the_project(run, tests)
        except PcError as e:
            if not stop:
                raise
            config["fault"] = str(e)
    return config


def texts(config):
    """Refuse a value that may not go on a command line."""
    for key, value in config.items():
        if not isinstance(value, str) or not VALUE.fullmatch(value):
            raise PcError(f"the PC config's `{key}` holds a character that is not allowed", 2)


def real(path):
    """`path` with every link followed; None when a link leads to itself or a folder on the way cannot be read."""
    try:
        found = Path(path).resolve()
        with contextlib.suppress(FileNotFoundError, NotADirectoryError, PermissionError):
            found.stat()  # from Python 3.13 on resolve() leaves a link to itself in the path without an error
    except (OSError, RuntimeError):  # RuntimeError: a link to itself, before Python 3.13
        return None
    return found


def project_folders():
    """The real places of the project: its folders, those in use and the default ones, whatever GAMELAB_WORK_DIR says,
    and what the links in them and in the folders directly below them lead to."""
    beside = paths.main_checkout().parent
    names = (*pc_remote.WORK_FOLDERS, paths.NOTES_DIR_NAME)
    notes = os.environ.get(paths.NOTES_DIR_ENV)
    todo = [(folder, 0) for folder in (
        paths.main_checkout(), paths.work_dir(), paths.game_dir(), *([Path(notes).expanduser()] if notes else []),
        *(folder / name for folder in (beside, paths.work_dir().parent) for name in names))]
    found = {real(folder) for folder, _ in todo}
    while todo:
        folder, depth = todo.pop()
        with contextlib.suppress(OSError), os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_symlink():
                    found.add(real(entry.path))
                elif not depth and entry.name not in UNSEEN and entry.is_dir():
                    todo.append((entry.path, 1))
    return found - {None}


def resolve_here(config):
    """Put what the paths of a `here` config really are into it. A linked root would pass the check by its name, and the
    helper's ours() compares the real paths of processes."""
    given, wanted = config["wsl_root"].rstrip("/"), os.path.expanduser(tests_root(config))
    if not wanted.startswith("/"):
        raise PcError("the PC config's `tests_root` is not absolute", 2)
    for key, path in (("wsl_root", config["wsl_root"]), ("tests_root", wanted)):
        place = real(path)
        if place is None:
            raise PcError(f"the PC config's `{key}` has a link that leads to itself, or a folder that cannot be read", 2)
        if key == "wsl_root" or str(place) != tests_root(config):
            config[key] = str(place)
    python = os.path.expanduser(config["wsl_python"])  # a shell does it over ssh
    config["wsl_python"] = config["wsl_root"] + python[len(given):] if python.startswith(f"{given}/") else python


def away_from_the_project(*roots):
    """Refuse a root that is, holds or lies in a folder of the project: a run would write there past every guard of
    `fetch`."""
    project = project_folders()
    for root in roots:
        if any(root == p or root in p.parents or p in root.parents for p in project):
            raise PcError("the PC config's `wsl_root` or `tests_root` is, holds or lies in a folder of the project: a run "
                          "root is a folder of its own", 2)


def leads_out(root):
    """The first of faults(), for a printed line, or None."""
    return next((why for _, why in faults(root)), None)


def faults(root):
    """(relative path, why) of each thing below the run root `root` through which a run could write to another place:

    - a link to a folder outside of the root, or to anything in the project. One to another file, as a .venv has one to its
      python, is fine;
    - a file of the work folders with a second hard link, whose other name may be a saved result;
    - a clone that is a worktree of another repository;
    - what cannot be told: a link to itself, a folder that cannot be read.

    No file is opened. Not looked into: what git and uv make, the trash, the temporary folder of a run, which no other
    run gets, and the record of an attempt: the helper reads it and puts a new file in its place, never through it, and
    pc_remote.mend() needs the command that this would refuse."""
    root, project, todo = Path(root), project_folders(), [Path(root)]

    def fault(entry, rel, parts):
        if RECORD.fullmatch(rel):
            return None
        if entry.is_symlink():
            target = real(entry.path)
            if target is None:
                return f"a link that leads to itself: {rel}"
            if root not in (target, *target.parents) and (
                    os.path.isdir(target) or not project.isdisjoint((target, *target.parents))):
                return f"a link that leads out of it: {rel}"
        elif entry.is_dir():
            if entry.name not in UNSEEN and rel != "trash" and not (parts[0] == "runs" and parts[2:] == ["tmp"]):
                todo.append(Path(entry.path))
        elif rel == f"{pc_remote.CLONE}/.git":
            return f"a .git that is a file and names another repository: {rel}"
        elif parts[0] in pc_remote.WORK_FOLDERS and entry.stat(follow_symlinks=False).st_nlink > 1:
            return f"a file with a second hard link: {rel}"
    while todo:
        folder = todo.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    rel = os.path.relpath(entry.path, root)
                    with contextlib.suppress(FileNotFoundError):  # a live run took it away meanwhile
                        if why := fault(entry, rel, rel.split("/")):
                            yield rel, why
        except (FileNotFoundError, NotADirectoryError):
            pass
        except OSError:
            rel = folder.relative_to(root).as_posix()
            yield rel, f"a folder that cannot be read: {rel}"


def unit_of(pid, proc="/proc"):
    """The unit that `systemd-run` made for the process, or None. Any other unit holds more than the run: that of a login
    session, or one whose main process is the program that started the run."""
    try:
        text = Path(proc, str(pid), "cgroup").read_text(encoding="utf-8")
        found = re.search(r"/(run-[\w-]+\.service)$", text, re.M)
        main = found and subprocess.run(["systemctl", "--user", "show", "--property=MainPID", "--value", found[1]],
                                        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return found[1] if main == str(pid) else None


def record_of(root, name, wrong=True):
    """The record of the run's last attempt, {} when there is none. One that cannot be read says nothing about the
    process, so that is said, never that there is none. `wrong`: whether something is wrong below the run root too."""
    folder = Path(root, "runs", name)
    if not re.fullmatch(pc_remote.NAME, name) or not folder.is_dir():
        return {}
    try:
        return pc_remote.sound_attempt(folder)[1]
    except (OSError, ValueError) as e:
        first = "take away what is wrong below the run root (`runs` names it), " if wrong else ""
        raise PcError(f"the record of {name} cannot be read, so its process is not known; look for it with "
                      f"`ps -A -o pid,pgid,lstart,args | grep runs/{name}/`, and end its group with "
                      f"{END_GROUP.format('PGID')}; " + UNREADABLE.format(name, first), 2, f"{type(e).__name__}: {e}") from None


def left_line(name, left):
    """For a printed line: the processes of the run that outlived its leader."""
    pids = " ".join(map(str, left))
    return (f"processes of the group of {name} that are still live: {pids}; its leader is gone, so nothing ends them: look at "
            f"them with `ps -o pid,lstart,args -p {','.join(map(str, left))}`, then `kill {pids}`")


def by_hand(root, name):
    """How to end the run without the helper, for a printed line."""
    try:
        record = record_of(root, name)
    except PcError as e:
        return str(e)
    left = pc_remote.left_of(record)
    if left:
        return f"{left_line(name, left)}; {AFTERWARDS.format(name)}"
    pid = record.get("pid")
    if pid is None or pc_remote.pid_start(pid) != record["start"]:
        return f"no live process of {q.clean(name)} was found"
    unit = unit_of(pid)
    return f"to end it by hand: process {pid}, {END_GROUP.format(pid)}" \
        + (f", or `systemctl --user stop {unit}`" if unit else "") + f"; {AFTERWARDS.format(name)}"


def here_config():
    """The config when this machine is the PC (`here`), else None; also None for one that cannot be used, which main()
    refuses with its reason."""
    try:
        config = load_config()
    except PcError:
        return None
    return config if "here" in config else None


def capped(config, argv):
    """`argv`, a python of this machine with its arguments, under the cap of `threads`. The option names the run root, so
    that the helper's ours() finds the process: `threads` moves it while it runs, and `check` counts it."""
    line = [argv[0], "-X", f"{ROOT_OPTION}={config['wsl_root']}", *argv[1:]]
    if pc_remote.cap_of(config["wsl_root"]) is None:
        return line
    wrapper = f"{config['wsl_root']}/{pc_remote.WRAPPER}"
    if not os.path.exists(wrapper):
        raise PcError(no_wrapper(wrapper, there=False), 2)
    return [wrapper, "-I", "-c", "import os, sys; os.execv(sys.argv[1], sys.argv[1:])", *line]


def no_wrapper(python, there):
    """Nothing can be started through the wrapper of the cap, so `threads` cannot write it again either: say how."""
    return (f"the wrapper of the cap, {python}, " + ("does not start its python" if there else "is missing on the PC")
            + '; set "wsl_python" in the PC config (pc.json) to a python of the PC (python3), run `pc.py threads N`, '
            "then set it back")


def tests_root(config):
    return config.get("tests_root") or posixpath.normpath(config["wsl_root"]) + "-tests"


class Ssh:
    """The PC. `call` runs one verb of the helper; `anchor` has Windows start a run that outlives the connection."""
    run_root = None  # of a tests root: the root that it must stay away from

    def __init__(self, config):
        self.config, self.root, self.python = config, config["wsl_root"], config["wsl_python"]
        self.source = HELPER.read_bytes()
        self.sha = hashlib.sha256(self.source).hexdigest()
        self.helper = f"{self.root}/staging/helper-{self.sha[:12]}.py"
        names = {**self.private(), tests_root(config): "PCTESTS", self.root: "PCROOT"}
        self._names = {k.lower(): v for k, v in names.items()}
        self._rx = re.compile("|".join(re.escape(n) + (r"(?![\w.-])" if names[n] == "HOME" else "")
                                       for n in sorted(names, key=len, reverse=True)), re.I)

    def private(self):
        """{what no printed line may hold: what stands there instead}, beside the two roots."""
        ssh = self.config["ssh"]
        return {f"/home/{self.config['user']}": "HOME", ssh: "<pc>", **{p: "<pc>" for p in ssh.split("@") if p}}

    def scrub(self, text):
        """`text` with <pc> for the ssh destination and each part of it, PCROOT for the run root and HOME for
        /home/<user>. The bare `user` stays, it may be part of any word, and so does the distro's name."""
        return self._rx.sub(lambda m: self._names[m[0].lower()], text)

    def argv(self, command):
        c = self.config
        return [*SSH, c["ssh"], f"wsl.exe -d {c['distro']} -u {c['user']} --cd / -- {' '.join(command)}"]

    def guard(self):
        """Refuse a run root through which a run would write elsewhere: only Here can look."""

    def stopping(self, name):
        """What is wrong below the run root while the run `name` is stopped all the same, or None: only Here can look."""

    def refuse_unsorted(self):
        """Refuse a new attempt while a half-written result may lie where it reads: only Here stops a run so."""

    def environment(self):
        """What a process started here gets; None: what this one has."""

    def run(self, argv, stdin, timeout):
        """One process: (exit code, stdout, stderr), as bytes. wsl.exe writes its own messages as UTF-16."""
        try:
            p = subprocess.run(argv, input=stdin, capture_output=True, timeout=timeout, env=self.environment())
        except subprocess.TimeoutExpired:
            raise PcError(f"the PC did not answer within {timeout:g} s") from None
        except OSError as e:
            raise PcError(f"{argv[0]} could not be started ({type(e).__name__})", detail=str(e)) from None
        return p.returncode, p.stdout.replace(b"\0", b""), p.stderr.replace(b"\0", b"")

    @staticmethod
    def reply(result):
        """The reply and its download from the last `@@pc ` line; a missing one is a failure whatever the exit code."""
        code, out, err = result
        text = "\n".join(b.decode("utf-8", "replace")[-20000:] for b in (out, err))
        lines = [line.strip(b"\r") for line in out.split(b"\n")]
        at = max((i for i, line in enumerate(lines) if line.startswith(MARK)), default=None)
        if at is None:
            raise PcError(f"the PC gave no answer (exit {code})", detail=text)
        try:
            reply, download = json.loads(lines[at][len(MARK):]), base64.b64decode(b"".join(lines[at + 1:]))
            if not isinstance(reply, dict):
                raise ValueError("not an object")
            return reply, download
        except ValueError:
            raise PcError(f"the PC's answer cannot be read (exit {code})", detail=text) from None

    def install(self):
        """Write the helper beside its place, and rename it only when its sha256 is right."""
        if self.run_root:
            self.mark()
        new, end = f"{self.helper}.$$", f"PC_{self.sha}"
        hash_it = "import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())"
        script = (f"mkdir -p {self.root}/staging || exit 1\ncat > {new} <<'{end}'\n{self.source.decode('ascii')}{end}\n"
                  f"if [ \"$({self.python} -I -c \"{hash_it}\" {new})\" = {self.sha} ]\n"
                  f"then mv {new} {self.helper} && echo installed {self.sha}\nelse rm -f {new}; exit 1\nfi\n")
        code, out, err = self.run(self.argv(["bash", "-s"]), script.encode("ascii"), CALL_TIMEOUT)
        if f"installed {self.sha}".encode() not in out:
            raise PcError(f"the helper could not be installed on the PC (exit {code})",
                          detail=(out + b"\n" + err).decode("utf-8", "replace"))

    def mark(self):
        """Have the PC check that this root may be a tests root, and mark it, before anything is written there: the
        helper runs from standard input."""
        script = (f"far = {{'__name__': 'pc_remote'}}\nexec({self.source.decode('ascii')!r}, far)\n"
                  f"far['respond'](lambda: (far['mark_tests'](far['Path']({self.root!r}), {self.run_root!r}), "
                  "({'ok': True}, b''))[1])\n")
        self.checked(self.reply(self.run(self.argv([self.python, "-I", "-X", "utf8", "-"]), script.encode("ascii"),
                                         CALL_TIMEOUT))[0])

    @staticmethod
    def checked(reply):
        """Raise what the helper reports."""
        if reply.get("ok") is not True:
            error = str(reply.get("error") or "no reason given")
            if reply.get("refused"):
                raise PcError(q.clean(error), int(reply["refused"]), str(reply.get("traceback") or ""))
            raise PcError(f"the helper failed on the PC: {q.clean(error.splitlines()[0])}",
                          detail=str(reply.get("traceback")))

    def call(self, verb, payload=None, timeout=None, **args):
        """Run one verb; returns its data and its download, both verified."""
        payload = payload or b""
        timeout = timeout or CALL_TIMEOUT + len(payload) / SLOWEST
        request = {"verb": verb, "args": args, "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
        stdin = json.dumps(request).encode("ascii") + b"\n" + base64.encodebytes(payload)
        argv = self.argv([self.python, "-I", "-X", "utf8", self.helper])
        result = self.run(argv, stdin, timeout)
        if MARK not in result[1] and b"can't open file" in result[1] + result[2]:
            self.install()
            result = self.run(argv, stdin, timeout)
        if MARK not in result[1] and result[0] in (126, 127) and self.python.endswith(f"/{pc_remote.WRAPPER}"):
            self.no_wrapper(result)
        reply, download = self.reply(result)
        self.checked(reply)
        if len(download) != reply["bytes"] or hashlib.sha256(download).hexdigest() != reply["sha256"]:
            raise Damaged(f"the download arrived damaged ({len(download)} of {reply['bytes']} bytes, or another sha256)")
        return reply["data"], download

    def no_wrapper(self, result):
        there = self.run(self.argv(["test", "-e", self.python]), b"", CALL_TIMEOUT)[0] != 1
        raise PcError(no_wrapper(self.python, there), detail=b"\n".join(result[1:]).decode("utf-8", "replace"))

    def runner(self, name, attempt):
        if not re.fullmatch(pc_remote.NAME, name):  # it goes on a command line
            raise ValueError(f"bad run name: {name!r}")
        return [self.python, "-I", "-X", "utf8", f"{self.root}/runs/{name}/pc_remote.py", "run", name, str(int(attempt))]

    def anchor(self, name, attempt):
        """Have Windows itself create the `wsl.exe` that holds the run: the WSL machine stops when its last session
        ends, and a process created this way keeps it up with no connection open (MEASURED, 2 runs)."""
        c = self.config
        line = f"wsl.exe -d {c['distro']} -u {c['user']} --cd {self.root} -- {' '.join(self.runner(name, attempt))}"
        script = ("$ProgressPreference='SilentlyContinue'\n"
                  "$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
                  f"-Arguments @{{CommandLine='{line}'}}\n"
                  "'@@pc ' + ($r | Select-Object ProcessId,ReturnValue | ConvertTo-Json -Compress)\n")
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        reply, _ = self.reply(self.run([*SSH, c["ssh"], "powershell -NoProfile -NonInteractive -EncodedCommand "
                                        + encoded], b"", CALL_TIMEOUT))
        if reply.get("ReturnValue") != 0:
            raise PcError(f"Windows did not start the run (code {reply.get('ReturnValue')})")


class Local(Ssh):
    """The same protocol on this machine, for the tests: no ssh, `config["wsl_root"]` a temporary folder."""

    def argv(self, command):
        return command

    def anchor(self, name, attempt):
        subprocess.Popen(self.runner(name, attempt), cwd=self.root, start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=self.environment())


class Here(Local):
    """The PC itself (`"here": true`): the helper is a child of this process, and a run a unit of the user's systemd."""

    def private(self):
        return {str(Path.home()): "HOME"}

    def argv(self, command):
        return ["env", *command]  # a program that is not there is exit 127, as over ssh: see call()

    def environment(self):
        """Without git's variables: a hook that calls pc.py has them, and they would name the project's repository."""
        return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    looked = False
    wrong = None  # what stopping() found
    UNSORTED = "unsorted"  # in the folder of a run that was stopped so: its broken results are still in their places

    def stopping(self, name):
        """Let the calls of a `stop` through although something is wrong, because the run may be doing harm. Not when the
        stop itself would go through it: then the line says how to end the run by hand."""
        found = list(faults(self.root))
        for rel, why in found:
            if rel in (".", "runs") or rel.split("/")[0] == "staging" or f"{rel}/".startswith(f"runs/{name}/"):
                raise PcError(f"the run root holds {q.clean(why)}, so nothing can be stopped through it; "
                              + by_hand(self.root, name), 2)
        self.looked = True
        below = f"the run root holds {q.clean(found[0][1])}" + (f", and {len(found) - 1} more" if found[1:] else "") \
            if found else None
        self.wrong = "; ".join(filter(None, (self.config.get("fault"), below))) or None
        record_of(self.root, name, bool(self.wrong))
        return self.wrong

    def mark_unsorted(self, name):
        """Before the stop, so that one that is cut leaves the mark. Returns the mark's path, or None for a run whose broken
        results were moved away when it ended: it is over, and its record says so."""
        folder = Path(self.root, "runs", name)
        if not re.fullmatch(pc_remote.NAME, name) or not (folder / "ticket.json").is_file():
            return None
        state = pc_remote.run_state(folder)
        if state not in ("queued", "running") and (state != "died" or record_of(self.root, name).get("state") == "died"):
            return None
        mark = folder / self.UNSORTED
        mark.touch()
        return mark

    def refuse_unsorted(self):
        for mark in sorted(Path(self.root, "runs").glob(f"*/{self.UNSORTED}")):
            if not (mark.parent / "fetched").exists():
                name = mark.parent.name
                raise PcError(f"{name} was stopped while something was wrong below the run root, so a half-written result may "
                              f"lie where a run takes it for a saved one: fetch {name} --partial, or drop {name}", 4)

    def run(self, argv, stdin, timeout):
        """While something is wrong the helper comes over standard input, as in mark(), without what moves results away:
        that would go through a link too."""
        if self.wrong and argv[-1:] == [self.helper]:
            script = (f"import io\nfar = {{'__name__': 'pc_remote'}}\nexec({self.source.decode('ascii')!r}, far)\n"
                      "far['set_aside_broken'] = lambda root, folder: None\n"
                      f"far['respond'](lambda: far['answer'](far['Path']({self.root!r}), io.BytesIO({stdin!r})))\n")
            argv, stdin = [*argv[:-1], "-"], script.encode("ascii")
        return super().run(argv, stdin, timeout)

    def guard(self):
        """Once a command: a push calls the helper for every part."""
        if not self.looked:
            why = leads_out(self.root)
            if why:
                raise PcError(f"the run root holds {q.clean(why)}; a run could write there past every guard of `fetch`: "
                              "take it away", 2)
            self.looked = True

    def call(self, verb, *a, **k):
        """`t_*` are the verbs of the tests root, which the helper looks at itself (apart())."""
        if not verb.startswith("t_"):
            self.guard()
        if verb in ("prepare", "resume"):
            self.refuse_unsorted()
        return super().call(verb, *a, **k)

    def anchor(self, name, attempt):
        """Have the user's systemd hold the run: a new session alone still belongs to the caller's unit, and a restart of
        that unit ends everything in it (systemd's default KillMode, control-group)."""
        if shutil.which("systemd-run"):
            unit = ["systemd-run", "--user", "--quiet", "--collect", f"--working-directory={self.root}", "--"]
            code, out, err = self.run([*unit, *self.runner(name, attempt)], b"", CALL_TIMEOUT)
            if code == 0:
                return
            write_log(self.scrub, f"systemd-run did not start {name} (exit {code}); it gets a session of its own\n"
                                  + (out + err).decode("utf-8", "replace"))
        super().anchor(name, attempt)  # of two runners only one can take the attempt: pc_remote.take()
        return (f"{name} is no unit of systemd: it may end with the program that started it, when that is restarted "
                "(`systemd-run --user` is missing here or refused)")


def do_init(pc, args, say):
    made = pc.call("init")[0]["made"]
    say(f"init: made {', '.join(made)}" if made else "init: everything was there; nothing changed")


def cap_line(d):
    """What `threads` prints; `d` is what the helper's info() says."""
    if d["ours"] is None:
        return f"no cap: processors cannot be capped there; {d['processors']} processors"
    on, total = d["ours"]
    return (f"cap {d['cap']} of" if d["cap"] else "no cap;") + f" {d['processors']} processors; {on} of {total} " \
        "processes of ours on them"


def do_threads(pc, args, say):
    """Exit 1 while something of ours is not on the processors of the cap, or would be started outside of it."""
    tests, wrapper = tests_root(pc.config), f"{pc.root}/{pc_remote.WRAPPER}"
    d = pc.call("info", tests=tests)[0] if args.n is None else pc.call("threads", n=args.n, tests=tests)[0]
    say(cap_line(d))
    outside = bool(d["cap"]) and pc.config["wsl_python"] != wrapper
    if outside:
        say(f'the cap does not hold for what starts now: the PC config (pc.json) needs "wsl_python": "{wrapper}"')
    return 1 if outside or d["ours"] and d["ours"][0] < d["ours"][1] else 0


def do_check(pc, args, say):
    d = pc.call("info", tests=tests_root(pc.config))[0]
    cap = ""
    if d.get("cap") and d["usable"] is not None:
        on, total = d["ours"]
        cap = f", ours on {d['usable']} (cap {d['cap']}), {total - on} of {total} processes outside the cap"
        if d["usable"] > d["cap"]:
            say(f"pc: reachable; {d['processors']} processors{cap}; the PC config (pc.json) needs "
                f'"wsl_python": "{pc.root}/{pc_remote.WRAPPER}"')
            return 2
    memory = "memory free unknown" if d["memory_free"] is None else f"{d['memory_free'] // 10**9} GB memory free"
    runs = "runs: {live} live, {queued} queued, {to_fetch} to fetch".format(**d["runs"])
    inputs = Inputs(pc, SIM_INPUTS)
    say(f"pc: reachable; {d['processors']} processors{cap}; {memory}; {d['disk_free'] // 10**9} GB disk free; "
        f"{inputs.line().replace('inputs: ', 'inputs ')}; {runs}")
    if args.link:
        link(pc, say)
    return 6 if inputs.send else 0


def path_word(host):
    """`direct` or `relayed`: how Tailscale reaches the PC now; `unknown` when it cannot be told. A relay makes every
    transfer slow, whatever program does it. Nothing of the status but this word is kept."""
    program = shutil.which("tailscale") or TAILSCALE_APP
    host = host.lower()
    try:
        out = subprocess.run([program, "status", "--json"], stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
        peers = [p for p in json.loads(out.stdout)["Peer"].values()
                 if host in (p["HostName"].lower(), p["DNSName"].split(".")[0].lower(), *(p["TailscaleIPs"] or ()))]
        if len(peers) == 1:
            return "direct" if peers[0]["CurAddr"] else "relayed"
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return "unknown"


def link(pc, say):
    """Time 4 MB each way, less the time of an empty call; random bytes up, so that compression cannot help."""
    def timed(*a, **k):
        start = time.monotonic()
        pc.call(*a, timeout=LINK_TIMEOUT, **k)
        return time.monotonic() - start
    empty = timed("echo")
    seconds = {"up": timed("echo", os.urandom(LINK_BYTES), back=False), "down": timed("blob", n=LINK_BYTES)}
    rate = {k: LINK_BYTES / 1e6 / max(s - empty, 0.001) for k, s in seconds.items()}
    word = "here" if "here" in pc.config else path_word(pc.config["ssh"].rpartition("@")[2])
    folder = paths.work_dir("pc-runs")
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "link.json", "w", encoding="utf-8", newline="\n") as f:
        json.dump({"bytes": LINK_BYTES, "empty_call_s": round(empty, 2), "up_mb_s": round(rate["up"], 3),
                   "down_mb_s": round(rate["down"], 3), "path": word}, f, indent=1)
    say(f"link: up {rate['up']:.2f} MB/s, down {rate['down']:.2f} MB/s, path {word}")


def git(tree, *args, code=3, stdin=None, env=None):
    """git in a tree of this machine. A failure ends with `code`. `env`: variables on top of this process's."""
    p = subprocess.run(["git", "-C", str(tree), *args], input=stdin, capture_output=True, text=True,
                       env=env and {**os.environ, **env})
    if p.returncode:
        raise PcError(f"git {args[0]} failed on this machine (exit {p.returncode})", code, p.stderr)
    return p.stdout.strip()


def clean_tree(path):
    """The top folder of the tree at `path` and its HEAD, if nothing in it is changed or untracked."""
    top = Path(git(path, "rev-parse", "--show-toplevel", code=2))
    changed = git(top, "status", "--porcelain", "--untracked-files=normal").splitlines()
    if changed:
        raise PcError(f"the tree has changes that are not committed ({len(changed)} files); nothing was sent", 6,
                      "\n".join(changed))
    return top, git(top, "rev-parse", "HEAD")


def refuse_keys(tree, commits, known=None):
    """R12, for every file of `commits`; with `known`, commits that the PC has, for every file that a commit it has not
    adds or changes: a bundle brings them all."""
    if known is None:
        names = "".join(git(tree, "ls-tree", "-r", "-z", "--name-only", c) for c in commits)
    else:
        between = git(tree, "rev-list", *commits, *(f"^{k}" for k in known))
        names = git(tree, "diff-tree", "--stdin", "-r", "-m", "--root", "-z", "--name-only", "--no-renames",
                    "--no-commit-id", "--diff-filter=d", stdin=between + "\n")
    keys = sorted({f for f in names.split("\0") if f and not pc_remote.allowed(f"afk-work/{f}")})
    if keys:
        where = "the commit holds" if known is None else "an earlier commit that the PC has not holds"
        raise PcError(f"{where} {len(keys)} files that may not go to the PC (R12)", 4, "\n".join(keys))


def send_code(pc, path, base=None):
    """Make sure the PC has the HEAD of the clean tree at `path`, and `base` (a ref of it, `origin/main`) when given.
    Returns the commit. Only what the PC lacks is bundled."""
    top, commit = clean_tree(path)
    refuse_keys(top, [commit])
    refs = {commit: "HEAD"}
    if base is not None:
        name = git(top, "rev-parse", "--symbolic-full-name", base, code=2)
        if not name:  # a bundle carries refs, not bare commits
            raise PcError("the base is not the name of a branch", 2)
        refs.setdefault(git(top, "rev-parse", f"{name}^{{commit}}"), name)
    answer = pc.call("have", commits=list(refs))[0]
    missing = answer["missing"]
    if missing:
        kinds = git(top, "cat-file", "--batch-check", stdin="".join(t + "\n" for t in answer["tips"]))
        known = [line.split()[0] for line in kinds.splitlines() if line.split()[1] == "commit"]
        refuse_keys(top, missing, known)
        out = paths.work_dir("pc-sync") / "out"
        out.mkdir(parents=True, exist_ok=True)
        bundle = out / f"{commit[:12]}.bundle"
        wanted = [refs[c] for c in missing]
        try:
            git(top, "bundle", "create", "-q", str(bundle), *wanted, *(f"^{k}" for k in known))
            pc.call("receive", bundle.read_bytes(), timeout=CODE_TIMEOUT, refs=wanted, commits=missing)
        finally:
            bundle.unlink(missing_ok=True)
    return commit


def make_tree(pc, name, commit):
    """The PC's run tree of `name`: {"made": bool, "digests": {...}}. pc.call("untree", name=...) removes it."""
    return pc.call("tree", timeout=CODE_TIMEOUT, name=name, commit=commit, uv=pc.config["uv"])[0]


def mac_digests(tree):
    try:
        return pc_remote.digests(Path(tree))
    except pc_remote.Refused as e:
        raise PcError(f"on this machine, {e}", 6, e.detail) from None
    except OSError as e:
        raise PcError("the tree on this machine has no .venv or no uv.lock", 6, str(e)) from None


def do_code(pc, args, say):
    say(f"code: {send_code(pc, args.tree)[:8]} present")


def mac_base():
    """The folder that holds the work folders: every path that both machines share is relative to it."""
    work = paths.work_dir()
    if work.name != "afk-work":  # the paths start with it
        raise PcError("the work folder in use is not named afk-work (GAMELAB_WORK_DIR)", 2)
    return work.parent


def minutes(size, key):
    """How long `size` bytes take at the rate of the last `check --link`, for a printed line; empty without one."""
    try:
        rate = json.loads((paths.work_dir("pc-runs") / "link.json").read_text(encoding="utf-8"))[key]
        return f", at most {math.ceil(size / 1e6 / rate / 60)} min" if rate > 0 else ""
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def stream_key():
    return codec.request_key() or None  # an empty file is no key


def full_streams(known):
    """{sha256: size} of the full files in `known`, the `files` of the cache, that travel as other bytes."""
    return {sha: size for way in known.values() for sha, (size, _, cleaned) in way.items() if sha != cleaned}


def clean_entries(base, files, cache, rehash, scrub):
    """Change the entry of each stream in `files`, a manifest of `base`, to that of its cleaned bytes. `cache` keeps
    {direction: {sha256 of the full file: [its size, cleaned size, cleaned sha256]}}, and {sha256: whether it holds a
    game stream} of the files that are no streams by their names, under a stamp of all else that decides these. Game
    packs are only compared by sha256 with the full streams: they are not opened."""
    key, dirty, unsure = stream_key(), False, []
    stamp = hashlib.sha256(json.dumps([clean_streams.VERSION, clean_streams.RULES,
                                       key and hashlib.sha256(key).hexdigest()]).encode()).hexdigest()
    known, others = {way: {} for way in clean_streams.KINDS}, {}
    try:
        old = json.loads(cache.read_text(encoding="utf-8"))
        if old["stamp"] == stamp and not rehash:
            known, others = {way: dict(old["files"][way]) for way in known}, dict(old["others"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    for rel in [rel for rel in files if clean_streams.side(rel)]:
        way = clean_streams.side(rel)
        entry = known[way].get(files[rel][1])
        if entry is None:
            try:
                data = (base / rel).read_bytes()
            except FileNotFoundError:  # it went away since the manifest was made
                del files[rel]
                continue
            try:
                new = clean_streams.clean(data, way, key)[0]
            except clean_streams.Unsure as e:
                unsure.append(f"{rel}: {e}\n")
                continue
            entry = [len(data), len(new), hashlib.sha256(new).hexdigest()]
            known[way][hashlib.sha256(data).hexdigest()] = entry  # of what was read: it may have changed since
            dirty = True
        files[rel] = entry[1:]
    full = full_streams(known)
    for rel in [rel for rel in files if not clean_streams.side(rel)]:
        path, sha = base / rel, files[rel][1]
        if sha not in full and sha not in others and not clean_streams._is_pack(rel):
            try:
                data = path.read_bytes()
            except FileNotFoundError:
                del files[rel]
                continue
            sha = hashlib.sha256(data).hexdigest()
            files[rel] = [len(data), sha]
            others[sha] = clean_streams.disguised(data, key)
            dirty = True
        if sha in full or others.get(sha):
            unsure.append(f"{rel}: a stream that may not travel as it is, under a name that is no stream's\n")
        elif path.is_symlink() and clean_streams.side(os.path.realpath(path)):
            unsure.append(f"{rel}: a link to a stream under a name that is no stream's\n")
    if dirty:
        pc_remote.write_json(cache, {"stamp": stamp, "files": known, "others": others})
    if unsure:
        raise PcError(f"{len(unsure)} streams cannot be cleaned of login tokens, so no inputs are compared or sent (R15)"
                      f"{'' if key else '; keys/request.key is missing in the work folder'}; "
                      f"log: {write_log(scrub, ''.join(unsure))}", 6)


def mac_manifest(patterns, rehash=False, scrub=str):
    """(files, left) of pc_remote.manifest() for this machine's files of `patterns`, the streams as they travel. The
    names of streams that cannot be cleaned go to a log here, through `scrub`: scripts/gate.py keeps none."""
    cache, base = paths.work_dir("pc-sync"), mac_base()
    cache.mkdir(parents=True, exist_ok=True)
    files, left = pc_remote.manifest(base, patterns, cache / "manifest-cache.json", rehash)
    clean_entries(base, files, cache / "clean-cache.json", rehash, scrub)
    return files, left


class Inputs:
    """The files of a scope on both sides, compared by size and sha256."""

    def __init__(self, pc, patterns, rehash=False):
        self.base = mac_base()
        self.files, self.left = mac_manifest(patterns, rehash, pc.scrub)
        answer = pc.call("compare", packed_manifest(self.files), timeout=COMPARE_TIMEOUT,
                         patterns=patterns, rehash=rehash)[0]
        send = {*answer["missing"], *answer["differs"]}
        self.send = [rel for rel in self.files if rel in send]
        self.size = sum(self.files[rel][0] for rel in self.send)
        self.pc_only, self.runs = answer["pc_only"], answer["runs"]
        self.total = len(self.files) - answer["results"]  # what a run changed there is compared by its fetch

    def line(self):
        head = f"inputs: {self.total - len(self.send)} of {self.total} files in step"
        if self.send:
            head += f", {len(self.send)} to send ({self.size / 1e6:.1f} MB{minutes(self.size, 'up_mb_s')})"
        return f"{head}, {len(self.pc_only)} pc-only"

    def parts(self):
        """The files to send in parts of whole files, in manifest order; one over PART is a part alone."""
        part, size = [], 0
        for rel in self.send:
            if part and size + self.files[rel][0] > PART:
                yield part
                part, size = [], 0
            part.append(rel)
            size += self.files[rel][0]
        if part:
            yield part

    def pack(self, part):
        """A tar.gz of `part` as the files are now, the streams cleaned, without those that are no longer as the manifest
        has them: only what mac_manifest() has judged leaves this machine."""
        out, key = io.BytesIO(), stream_key()
        with tarfile.open(fileobj=out, mode="w:gz", compresslevel=6) as tar:
            for rel in part:
                try:
                    with open(self.base / rel, "rb") as f:
                        data, mtime = f.read(), os.fstat(f.fileno()).st_mtime
                except FileNotFoundError:
                    continue
                if way := clean_streams.side(rel):
                    try:
                        data = clean_streams.clean(data, way, key)[0]
                    except clean_streams.Unsure:  # it changed since the manifest was made
                        continue
                if [len(data), hashlib.sha256(data).hexdigest()] != self.files[rel]:
                    continue
                member = tarfile.TarInfo(rel)
                member.size, member.mtime = len(data), mtime
                tar.addfile(member, io.BytesIO(data))
        return out.getvalue()


def formations_file(verb):
    """`write` or `stale` of tools.record_file for the store and the file of the work folder in use. Refused when only the
    variable says spool-only: the store is here, and both would pass over it."""
    from tools import record_file  # only here: it brings the whole search with it
    base = paths.work_dir("history")
    if os.environ.get("GAMELAB_HISTORY_SPOOL_ONLY") == "1" and (base / "battles.db").exists() \
            and not (base / "SPOOL_ONLY").exists():
        raise PcError("GAMELAB_HISTORY_SPOOL_ONLY is set on the machine with the history store: unset it (R16)", 6)
    try:
        return getattr(record_file, verb)(base)
    except sqlite3.Error as e:
        raise PcError("the history store cannot be read for the file of the record formations (R16)", 6, repr(e)) from None


def do_inputs(pc, args, say):
    patterns = [*SCOPES[args.scope], *args.needs]
    inputs = Inputs(pc, patterns, args.rehash)
    if inputs.left:
        log = write_log(pc.scrub, "".join(f"{rel}: {why}\n" for rel, why in inputs.left))
        say(f"left out: {len(inputs.left)} links; log: {log}")
    changed, outside = 0, []
    if args.push or args.prune:
        if any(inputs.runs.values()):
            raise PcError("a run is queued, live or not fetched yet: its inputs stay as they are", 5)
        if args.push and formations_file("write"):
            say("record formations: the file was written anew from the store")
            inputs = Inputs(pc, patterns)
        if args.prune and not inputs.files:
            raise PcError("this machine has no file of the scope: nothing to compare the PC with", 6)
        if args.push and inputs.size > args.limit * 1e6:
            raise PcError(f"{inputs.size / 1e6:.1f} MB to send is over the limit of {args.limit} MB; nothing was sent "
                          "(--limit MB raises it)", 4)
        if args.push:
            for part in inputs.parts():
                reply = pc.call("apply", inputs.pack(part), patterns=patterns,
                                members={rel: inputs.files[rel] for rel in part})[0]
                outside += reply["outside"]
                changed += len(reply["failed"]) - len(reply["outside"])
            if changed:
                say(f"{changed} changed while packing")
            if outside:
                say(f"{len(outside)} failed: a link on the PC leads to a place where no input may go: "
                    f"{q.clean(', '.join(outside[:5]))}")
        if args.prune:
            reply = {"moved": 0}
            if inputs.pc_only:
                reply = pc.call("prune", patterns=patterns, paths=inputs.pc_only)[0]
            say(f"pruned: {reply['moved']} files" + (f", now in trash/{reply['n']}" if reply["moved"] else ""))
        inputs = Inputs(pc, patterns)
    say(inputs.line())
    if inputs.pc_only:
        first = ", ".join(inputs.pc_only[:5]).encode("utf-8", "replace").decode()
        more = f" and {len(inputs.pc_only) - 5} more" if len(inputs.pc_only) > 5 else ""
        log = write_log(pc.scrub, "".join(f"{rel}\n" for rel in inputs.pc_only))
        say(f"pc-only: {q.clean(first)}{more}; log: {log}")
    return 6 if inputs.send or changed or outside else 0


def do_sweep(pc, args, say):
    patterns = SCOPES[args.scope]
    files, _ = mac_manifest(patterns, scrub=pc.scrub)
    c = clean_streams.check(pc_remote.scope_files(mac_base(), patterns)[0], stream_key(),
                            clean_streams.private_streams(mac_base()))
    say(f"travels: {c.streams} streams, {c.cleaned} cleaned ({c.fields} fields), {c.blanked} blanked; left: "
        f"{c.fields_left} fields, {c.values_left} of {c.values} values in {c.files} files"
        + (f"; {len(c.unsure) + c.disguised} not judged" if c.unsure or c.disguised else "")
        + (f"; HTTP heads that name a token field: {', '.join(f'{w} {n}' for w, n in sorted(c.words.items()))}"
           if c.words else ""))
    bad = bool(c.fields_left or c.values_left or c.unsure or c.disguised or c.words)
    if args.local:
        return int(bad)
    cache = paths.work_dir("pc-sync") / "clean-cache.json"
    known = json.loads(cache.read_text(encoding="utf-8"))["files"] if cache.is_file() else {}  # none: no file at all
    told = {"full": full_streams(known), "streams": {rel: e for rel, e in files.items() if clean_streams.side(rel)}}
    found = pc.call("sweep", packed_manifest(told), timeout=COMPARE_TIMEOUT, roots=args.root)[0]
    full, outside, archives, unread = (found[kind][0] for kind in ("full", "outside", "archives", "unread"))
    line = f"pc: {full} full captures, {outside} streams outside the inputs, {archives} archives not read"
    if unread:
        line += f", {unread} folders or files that cannot be read"
    names = "".join(f"{kind}: {name}\n" for kind, (_, some) in found.items() for name in some)
    say(line + (f"; log: {write_log(pc.scrub, names)}" if names else ""))
    return int(bad or bool(names))


def split_off(arguments):
    """The arguments before the first `--`, and what follows it."""
    at = arguments.index("--") if "--" in arguments else len(arguments)
    return arguments[:at], arguments[at + 1:]


def equal_climbs(text):
    """An output of `tools.score_pool check`: (the climbs that are equal at 1 worker and at N, its total as text). No climb
    counts when the total is not full or is not of the climbs that the output names."""
    total = re.findall(r"^climbs equal at 1 and (\d+) workers: (\d+) of (\d+)$", text, re.M)
    names = re.findall(r"^([a-z-]+): \d+ s with 1 worker, \d+ s with \d+$", text, re.M)
    if len(total) != 1:
        return set(), "no total line: the output is cut"
    _, n, of = total[0]
    return set(names) if n == of and len(set(names)) == int(of) else set(), f"{n} of {of} climbs equal"


def option(arguments, name):
    """Every value given to `--name`, as `--name V` or `--name=V`; None where it has none."""
    return [a[len(name) + 1:] if a != name else (arguments[i + 1] if i + 1 < len(arguments) else None)
            for i, a in enumerate(arguments) if a == name or a.startswith(name + "=")]


def is_day(text):
    try:
        return re.fullmatch(r"\d{4}-\d\d-\d\d", text or "") is not None and bool(datetime.date.fromisoformat(text))
    except ValueError:
        return False


def row_of(module, arguments):
    """The name of the row of MODULES for a command, None without one: `MODULE SUBCOMMAND` goes before `MODULE`."""
    return next((name for name in (" ".join([module, *arguments[:1]]), module) if name in MODULES), None)


def ticket_row(ticket):
    """The row a run was started under. A ticket from before rows had names has the module only; a gate has no row."""
    return ticket.get("row") or ticket["module"]


def record_stem(row):
    return row.replace(" ", ".")


def no_short_form(arguments, ruled, refuse):
    """For options that are not all known here: an abbreviation of one that a rule reads is refused, and `--`."""
    for a in arguments:
        name = a.partition("=")[0]
        if a == "--" or name.startswith("--") and name not in ruled and any(r.startswith(name) for r in ruled):
            refuse(f"write options in full, without {q.clean(name)}")


def in_full(arguments, known, refuse):
    """For a row that knows every option of its command: any other one is refused, an abbreviation and `--` too."""
    for a in arguments:
        name = a.partition("=")[0]
        if name.startswith("--") and name not in known:
            refuse(f"write options in full, without {q.clean(name)}")


def rank_rules(arguments, refuse):
    """R2 for `tools.frontier rank`; whether it plays nothing."""
    in_full(arguments, RANK_OPTIONS, refuse)
    given = {o: option(arguments, o) for o in RANK_OPTIONS}
    number = re.compile(r"[0-9]+").fullmatch
    if given["--results"]:
        refuse("leave --results out: a round is judged on the saved results that are in step")
    if len(given["--acct"] + given["--uid"]) != 1:
        refuse("tools.frontier rank needs one --acct or --uid")
    if len(given["--when"]) != 1 or not (is_day(given["--when"][0]) or number(given["--when"][0] or "")):
        refuse("tools.frontier rank needs one --when, a day YYYY-MM-DD or an epoch second: the clock decides the season's "
               "phase and the daily buff of each blocker")
    for name in RANK_NUMBERS:
        if not all(number(v or "") for v in given[name]):
            refuse(f"{name} takes a whole number")
    if given["--held-out"] and not given["--lever"]:
        refuse("--held-out goes with --lever")
    still = "--plan" in arguments or "--show" in arguments
    if given["--json"] and not still:
        refuse("leave --json out of a run that plays: `tools.upgrades value` reads rank-levers.json in the account's "
               "frontier folder")
    return still


def one_day(command, arguments, refuse):
    """`--date` exactly once, and a day."""
    days = option(arguments, "--date")
    if not days:
        refuse(f"{command} needs --date YYYY-MM-DD: its default follows the clock")
    if len(days) > 1:
        refuse(f"{command} takes one --date")
    if not is_day(days[0]):
        refuse(f"--date {q.clean(days[0] or '')} is no day YYYY-MM-DD")


def floor_rules(command, options, arguments, refuse):
    """R2 for a command of tools.modes that plays the floors of a tower and takes `options`; whether it plays nothing. What
    follows `--` goes to tools.lineup for every floor."""
    own, more = split_off(arguments)
    in_full(own, options, refuse)
    if "--" in more:
        refuse("one -- at most: what follows it goes to tools.lineup")
    value = False  # whether the argument may be the value of the option before it
    for a in more:
        name, eq, _ = a.partition("=")
        if not (value and not a.startswith("-") or a == "--plan" or name in SIZE_OPTIONS):
            refuse(f"after the -- only --plan and the options for the size of the search ({', '.join(SIZE_OPTIONS)}), in full, "
                   f"without {q.clean(name)}: another one changes what is played or for whom, and the file would lie there "
                   "as the floor's own result")
        value = name in SIZE_OPTIONS and not eq
    if len(option(own, "--acct")) != 1:
        refuse(f"{command} needs one --acct")
    one_day(command, own, refuse)
    if option(more, "--fit") and "--plan" not in more:
        refuse("name --effort: --fit chooses by this machine's speed")
    searches = option(own, "--searches")
    if searches and ("--carry" not in own or len(searches) > 1 or not re.fullmatch("[0-9]+", searches[0] or "")):
        refuse("--searches takes one whole number and goes with --carry")
    if "--records" in own and "--carry" not in own:
        refuse("--records goes with --carry")
    return "--show" in own or "--plan" in more


def dura_rules(arguments, refuse):
    """Also one tower for a run that plays: its floors are claimed by name until it is fetched (R5)."""
    still = floor_rules("tools.modes dura", DURA_OPTIONS, arguments, refuse)
    if not still and not one_tower(split_off(arguments)[0]):
        refuse("tools.modes dura needs one --tower T: without it the day chooses the towers")
    return still


def one_tower(own):
    towers = option(own, "--tower")
    return len(towers) == 1 and re.fullmatch("[0-9]+", towers[0] or "") is not None


def legend_rules(arguments, refuse):
    """Also one tower for each run: a floor starts from the results of the floors below it."""
    own = split_off(arguments)[0]
    if any(a.partition("=")[0] == "--report" for a in own):
        refuse("tools.modes legend-trial --report plays nothing: run it on this machine")
    still = floor_rules("tools.modes legend-trial", LEGEND_OPTIONS, arguments, refuse)
    if not one_tower(own):
        refuse("tools.modes legend-trial needs one --tower T: without it the clock and the newest reply choose the towers")
    return still


def hunt_rules(arguments, refuse):
    """R2 for `tools.modes dream-hunt`; whether it plays nothing, or recorded battles only."""
    in_full(arguments, HUNT_OPTIONS, refuse)
    if "--back-test" in arguments:
        return True  # it reads no account
    if len(option(arguments, "--acct")) != 1:
        refuse("tools.modes dream-hunt needs one --acct")
    one_day("tools.modes dream-hunt", arguments, refuse)
    if "--show" in arguments:
        return True
    teams = option(arguments, "--teams")
    if len(teams) > 1 or any(not t or t.startswith(("share:", "-")) for t in teams):
        refuse("--teams takes one FILE: the shared lineups come from the history store, which the PC does not have")
    if any(a.partition("=")[2 if a.startswith("--") else 0].startswith("share:") for a in arguments):
        refuse("--starts takes FILEs: the shared lineups come from the history store, which the PC does not have")
    if len(option(arguments, "--out")) != 1:
        refuse("tools.modes dream-hunt needs one --out FILE, a new name in the work folders: a result never takes the place "
               "of another")
    return False


def dream_rules(arguments, refuse):
    """R2 for `tools.modes dream-realm`; whether it plays nothing, or recorded battles only."""
    in_full(arguments, DREAM_OPTIONS, refuse)
    if "--back-test" in arguments:
        return True  # it reads no account
    if len(option(arguments, "--acct")) != 1:
        refuse("tools.modes dream-realm needs one --acct")
    one_day("tools.modes dream-realm", arguments, refuse)
    if "--show" in arguments:
        return True
    search, teams = option(arguments, "--search"), option(arguments, "--teams")
    if search not in (["climb"], ["charms"]):
        refuse("tools.modes dream-realm needs one --search climb or --search charms: `enumerate`, its default, has no row")
    stored = any(not t or t == "examples" or t.startswith("share:") for t in teams)
    if stored or search == ["climb"] and len(teams) != 1:
        refuse("name the start with one --teams FILE: the other starts of a climb come from the history store, which the PC "
               "does not have")
    if len(option(arguments, "--out")) != 1:
        refuse("tools.modes dream-realm needs one --out FILE, a new name in the work folders: its own name is the same for "
               "every run, and a result never takes the place of another")
    return False


def primal_rules(arguments, refuse):
    """R2 for `tools.primal climb`, which always plays."""
    in_full(arguments, PRIMAL_OPTIONS, refuse)
    if len(option(arguments, "--acct")) != 1:
        refuse("tools.primal climb needs one --acct")
    one_day("tools.primal climb", arguments, refuse)
    starts = option(arguments, "--start")
    if len(starts) > 1 or any(not s or s.startswith(("share:", "-")) for s in starts):
        refuse("--start takes `own` or one FILE: the shared lineups come from the history store, which the PC does not have")
    if len(option(arguments, "--out")) != 1:
        refuse("tools.primal climb needs one --out FILE, a new name in the work folders: a result never takes the place of "
               "another")
    return False


def score_rules(arguments, refuse):
    """R2 for `tools.score_pool`, which is a check."""
    if arguments[:1] != ["check"]:
        refuse("of tools.score_pool only `check` may run")
    in_full(arguments, ("--acct", "--date", "--budget", "--workers", "--out", "--climb"), refuse)
    if len(option(arguments, "--acct")) != 1:
        refuse("tools.score_pool check needs one --acct")
    one_day("tools.score_pool check", arguments, refuse)
    return False


def verdict_rules(arguments, refuse):
    """R2 for `tools.verdict check`, which is a check."""
    if "--play" not in arguments:
        refuse("tools.verdict check without --play plays nothing: run it on this machine")
    if arguments != ["check", "--play"]:
        refuse("tools.verdict takes exactly `check --play` here")
    return False


def loses_a_win(old, new):
    """Whether the saved floor `old` stays; both are the bytes of a result of tools.lineup. One with a team that wins every
    seed stays while `new`, of the same login, account state and pack, is no better evidence: a win on fewer seeds, or a loss
    on the same seeds or fewer. A `new` that is no such result takes no result's place, an `old` one keeps none."""
    def read(data):
        try:
            doc = json.loads(data)
            inputs, (stage,) = doc["inputs"], doc["stages"].values()
            account, seeds = inputs.get("account") or {}, len(inputs["seed_list"])
            return ((account.get("login_ms"), account.get("state"), inputs.get("pack_hash")), seeds,
                    seeds > 0 and any(r["wins"] >= seeds for r in stage["ranking"] + stage["placed"]))
        except (KeyError, TypeError, ValueError, AttributeError):
            return None
    was, now = read(old), read(new)
    if not was or not now:
        return bool(was)
    return was[2] and was[0] == now[0] and (now[1] < was[1] if now[2] else now[1] <= was[1])


def keeps_its_battles(old, new):
    """Whether the saved floor `old` of tools.floor_teams stays; both are the bytes of its files. Only one with host errors gives way,
    and only to a file of the same setup, seeds and formations with fewer: the tool plays no other floor again."""
    def read(data):
        try:
            doc = json.loads(data)
            inputs, (stage,) = doc["inputs"], doc["stages"].values()
            same = [inputs[k] for k in ("account", "pack_hash", "template_hash", "ults", "seed_list")], stage["records"]["forms"]
            return same, sum(f["host_errors"] for f in stage["formations"])
        except (KeyError, TypeError, ValueError, AttributeError):
            return None
    was, now = read(old), read(new)
    return not (was and now and was[0] == now[0] and now[1] < was[1])


KEEPS = {**dict.fromkeys(FLOOR_ROWS, loses_a_win), "tools.floor_teams": keeps_its_battles}  # by row: which file here is better than the one it may `replace`
def floor_teams_rules(arguments, refuse):
    """R2 for `tools.floor_teams`; whether it makes no result. `--verify` plays battles, but writes no file."""
    if arguments[:1] not in [[m] for m in FLOOR_TEAMS_MODES]:
        refuse("tools.floor_teams begins with legend-trial or dura")
    in_full(arguments, FLOOR_TEAMS_OPTIONS, refuse)
    if len(option(arguments, "--acct")) != 1:
        refuse("tools.floor_teams needs one --acct")
    one_day("tools.floor_teams", arguments, refuse)
    for name, form, text in (("--tower", "[0-9]+", "T"), ("--floors", "[1-9][0-9]*(-[1-9][0-9]*)?", "A or A-B")):
        given = option(arguments, name)
        if len(given) != 1 or not re.fullmatch(form, given[0] or ""):
            refuse(f"tools.floor_teams needs one {name} {text}")
    folder = option(arguments, "--out-dir")
    if folder and (len(folder) > 1 or not folder[0]):
        refuse("tools.floor_teams takes one --out-dir DIR")
    return "--plan" in arguments or "--verify" in arguments


RULES = {"tools.frontier rank": rank_rules, "tools.modes dura": dura_rules, "tools.modes dream-realm": dream_rules,
         "tools.modes legend-trial": legend_rules, "tools.modes dream-hunt": hunt_rules,
         "tools.primal climb": primal_rules, "tools.score_pool": score_rules, "tools.verdict check": verdict_rules,
         "tools.floor_teams": floor_teams_rules}  # the rows with a function of their own for R2


def one_unit(module, arguments):
    """None when the arguments name one unit, else the form that does. A number that comes later on the command line
    of tools.stage_pngs is an option's value or a usage error: its stages are one positional list."""
    number = re.compile(r"[0-9]+").fullmatch

    def alone(i):
        return i < len(arguments) and (i + 1 == len(arguments) or arguments[i + 1].startswith("--"))
    if module == "tools.stage_pngs":
        return None if alone(0) and number(arguments[0]) else "tools.stage_pngs STAGE --OPTION ..."
    if module == "tools.lineup":
        at = [i for i, a in enumerate(arguments) if a.partition("=")[0] in ("--stage", "--battle")]
        stages, battles = option(arguments, "--stage"), option(arguments, "--battle")
        value = (stages + battles + [None])[0] or "--"
        fine = len(at) == 1 and alone(at[0] + ("=" not in arguments[at[0]])) and not value.startswith("--")
        return None if fine and (battles or number(value)) else "one --stage N or one --battle GROUP"
    if module == "tools.frontier":
        small = option(arguments, "--blockers") == ["1"] and "--hero-levers" not in arguments
        form = "one --lever SPEC or more, or --blockers 1 without --hero-levers"
        return None if small or option(arguments, "--lever") else form
    if module == "tools.modes":
        own = split_off(arguments)[0]
        values = [option(own, name) for name in ("--tower", "--from-floor", "--to-floor")]
        fine = all(len(v) == 1 and number(v[0] or "") for v in values) and int(values[1][0]) == int(values[2][0])
        return None if fine else "one --tower T, and --from-floor F --to-floor F with the same F"
    floors = option(arguments, "--floors")
    return None if len(floors) == 1 and number(floors[0] or "") else "one --floors N"


def module_kind(module, arguments, canary):
    """R2: `check` or `search`, if the table allows this module with these arguments."""
    def refuse(why):
        raise PcError(f"{why} (R2)", 4)
    row = MODULES.get(row_of(module, arguments))
    if row is None and module in NO_ROW:
        why = NO_ROW[module]
        refuse(f"{q.clean(' '.join([module, *arguments[:1]]))} {why.get((arguments or [''])[0], why[''])}")
    if row is None:
        refuse(f"{q.clean(module)} is not in the table of what may run on the PC")
    rules = RULES.get(row_of(module, arguments))
    ruled = () if module == "tools.packdiff" else RULED  # no rule reads its options, and its --a and --out begin like some
    if not rules:
        no_short_form(arguments, ruled, refuse)
    if module == "tools.replay_all" and arguments not in ([], ["--streams", "records"]):
        refuse("tools.replay_all takes no arguments here but `--streams records`")
    if module == "tools.packdiff" and arguments[:1] != ["compare"]:
        refuse("of tools.packdiff only `compare` may run: `sample`, `audit`, `control` and `carry` read the history "
               "store, which the PC does not have")
    if module == "tools.raid" and arguments[:1] != ["search"]:
        refuse("of tools.raid only `search` may run")
    if module == "tools.raid":
        days = option(arguments, "--date")
        if not days or not all(map(is_day, days)):
            refuse("tools.raid search needs --date: its default follows the clock; the default is the last day of the "
                   "open phase, which tools.raid show prints")
    plan = rules(arguments, refuse) if rules else "--plan" in arguments
    if row is LINEUP:
        dates = option(arguments, "--buff-date")
        if option(arguments, "--fit") and not plan:
            refuse("name --effort: --fit chooses by this machine's speed")
        if module == "tools.lineup" and option(arguments, "--battle"):
            if dates:
                refuse("leave --buff-date out with --battle: a battle run plays no daily buff")
        elif not dates or not all((d or "").startswith("auto@") and is_day(d[5:]) for d in dates):
            refuse(f"{module} needs --buff-date auto@YYYY-MM-DD: the tool's own rule for each line on a fixed day (a "
                   "plain date forces the daily buff on regular lines too)")
    if row is LINEUP and not plan and {*option(arguments, "--search-order")} & {*rank.ORDERS}:
        refuse("--search-order speed or simple reads the history store, which the PC does not have: write the order into a file with "
               "`tools.learn order` here, push it, and name that file")
    if module == "tools.stage_pngs":
        wins = option(arguments, "--min-wins")
        if not option(arguments, "--acct"):
            refuse("tools.stage_pngs needs --acct")
        if not plan and (not wins or set(wins) != {"99"}):
            refuse("tools.stage_pngs needs --plan or --min-wins 99: the PC does not draw")
    if canary is not None:
        how, _, file = canary.partition("=")
        if how not in row["canary"] or (how == "overlap") != bool(file):
            refuse(f"--canary for {module}: {' or '.join(row['canary']) or 'none'} (overlap=FILE)")
        form = one_unit(module, arguments)
        if form:
            refuse(f"a canary is one unit: {form}")
    return "check" if plan else row["kind"]


def not_covered(module, arguments, file, pack):
    """Why the standing decision does not cover the overlap canary `module arguments` (one_unit() has passed) against
    `file`: the parts of the run that are not as `file` has them, or that cannot be judged; [] when there are none. It
    covers a unit that this machine holds, computed again. Settings left out count with the tool's default. A default
    that follows the account must be written out, because the file does not say how it came about. `pack` is
    tools.lineup.pack_hash() of the pack that the run plays."""
    from gamelab import luajit
    from gamelab.learn import budget
    from tools import lineup, raid
    try:
        doc = json.loads(file.read_bytes())
    except ValueError:
        return ["FILE is not JSON"]
    given, name = {"": []}, ""
    for a in arguments:
        if a.startswith("--"):
            name, eq, value = a.partition("=")
            if name in given:
                return [f"{name} is there twice"]
            given[name] = [value] if eq else []
        else:
            given[name].append(a)
    off = [f"{o}: no rule for it" for o in given if o and o not in FREE[module] and o not in JUDGED[module]]
    off += [f"{o}: not one value" for o in given if o in JUDGED[module] and o != "--captures" and len(given[o]) != 1]
    if off:
        return off
    missing = object()

    def at(*path):
        value = doc
        for key in path:
            value = value.get(key, missing) if isinstance(value, dict) else missing
        return value

    def value(option, default=None):
        return given[option][0] if option in given else default

    def same(part, want, have):
        """The values of a command line are text, those of a file numbers or text; None is `not given`."""
        if have is missing:
            off.append(f"{part}: not in FILE")
        elif (want is None) != (have is None) or str(want) != str(have):
            off.append(part)

    def folders(names):
        """The captures by name: the way to them is another one on each machine."""
        return sorted({re.split(r"[\\/]", str(n).rstrip("\\/"))[-1] for n in names})
    is_raid = module == "tools.raid"
    battle = value("--battle")
    if not isinstance(at("inputs"), dict) or not isinstance(at("stages"), dict) or (at("inputs", "raid") is missing) == is_raid \
            or not is_raid and (at("inputs", "battle") is missing) != (battle is None):
        return [f"FILE is not a result of {module}"]
    known = {*SHARED_INPUTS, "raid"} if is_raid else LINEUP_INPUTS
    off += [f"FILE has the input {q.clean(k)}: no rule for it" for k in at("inputs") if k not in known]

    # the unit, and that it is finished
    if is_raid:
        unit = str(at("inputs", "raid", "group"))
        same("--floors", value("--floors"), at("inputs", "raid", "floor"))
        same("--date", value("--date"), at("inputs", "raid", "date"))
    else:
        unit = (battle or value("--stage") or given[""][0]).partition(":")[0]
        same("the stage or battle", [int(unit)] if unit.isdecimal() else None, at("inputs", "stages"))
    ranking = at("stages", unit, "ranking")
    if list(doc["stages"]) != [unit] or not isinstance(ranking, list) or not ranking:
        off.append("FILE is no finished result of this unit")

    same("the pack", pack, at("inputs", "pack_hash"))
    engine = at("inputs", "engine")  # only LuaJIT is named
    same("the engine", luajit.stamp().get("engine"), None if engine is missing else engine)

    # the account and what it was read from
    if ("--acct" in given) == ("--uid" in given):
        off.append("the account: name it with --acct or --uid")
    else:
        try:
            uid = accounts.load().get(value("--acct")) if "--acct" in given else value("--uid")
        except accounts.AccountError:
            uid = None
        same("the account", uid if uid is not None else missing, at("inputs", "account", "uid"))
    captures = given.get("--captures", []) if module == "tools.stage_pngs" else given[""][is_raid:]
    have = at("inputs", "captures")
    if not captures:
        off.append("the captures: name them")
    elif not isinstance(have, list) or folders(captures) != folders(have):
        off.append("the captures")

    if is_raid:
        defaults = {"--screen": raid.SCREEN, "--link-screen": raid.LINK_SCREEN, "--top": raid.TOP,
                    "--place-max": raid.PLACE_MAX, "--final": raid.FINAL}
        for option_, field in RAID_FIELDS.items():
            same(option_, value(option_, defaults[option_]), at("inputs", "raid", field))
        same("--seeds", value("--seeds", raid.SEEDS), at("inputs", "seeds"))
        seeds = at("inputs", "seed_list")
        if not isinstance(seeds, list) or not seeds or seeds != raid.seed_list(seeds[0], len(seeds)):
            off.append("the seeds of FILE are not the tool's own")
        pool = at("inputs", "raid", "pool")
        if "--pool" not in given:
            off.append("--pool: name the heroes")
        elif not isinstance(pool, list) or value("--pool").split(",") != [str(h) for h in pool]:
            off.append("--pool")
        tried = at("stages", unit, "artifacts")
        try:
            tried = {str(a["artifact"]) for a in tried[0]["ranking"]}
        except (KeyError, IndexError, TypeError):
            tried = set()
        wanted = set() if value("--artifacts") == "none" else set((value("--artifacts") or "").split(","))
        if "--artifacts" not in given:
            off.append("--artifacts: name them, or none")
        elif not wanted <= tried or len(tried - wanted) > 1 or not tried:  # the template's own is always played
            off.append("--artifacts")
        return off

    parser = argparse.ArgumentParser()
    lineup.add_run_options(parser)
    default = vars(parser.parse_args([]))
    score, effort = value("--score", default["score"]), value("--effort", lineup.DEFAULT_EFFORT)
    if effort not in lineup.EFFORTS:
        return [*off, "--effort"]
    default.update(lineup.EFFORTS[effort])
    if score in lineup.VALUE_SCORES:
        default["place_when"] = "always"
    if battle is not None and "--ults" not in given:
        off.append("--ults: name it, a battle's default is its group's")
    else:
        same("--ults", value("--ults", default["ults"]), at("inputs", "ults"))
    settings = {f: value(o, default[f]) for o, f in LINEUP_FIELDS.items() if f != "ults"}
    for option_, field in LINEUP_FIELDS.items():
        if field != "ults":
            same(option_ + (" (of the effort)" if field in lineup.EFFORTS[effort] else ""), settings[field],
                 at("inputs", field))
    order = None
    if "--search-order" in given:
        try:
            order = budget.label(value("--search-order"))
        except OSError:
            order = "no such file"
    for field in ("score", "pool", "search_order", "search_budget", "search_further"):  # tools.lineup writes them only when they are not the default
        have, option_ = at("inputs", field), f"--{field.replace('_', '-')}"
        same(option_, order if field == "search_order" else value(option_, default[field]), default[field] if have is missing else have)
    part = at("stages", unit, "searched")
    if "--search-budget" not in given and isinstance(part, dict) and part.get("played") != part.get("of"):
        off.append(f"FILE is a search of {part.get('played')} of {part.get('of')} teams, and the run is one of all")
    if at("inputs", "what_if") != []:
        off.append("the what-if of FILE")
    records, source = at("inputs", "records"), value("--seed-from", default["seed_from"])
    on_squares = battle is None and settings["place_search"] == "squares" and str(settings["place"]) != "0"
    if source == "auto":
        source = "records" if on_squares else "none"
    if source == "none" and records is not missing or source != "none" and records is missing:
        off.append("--seed-from")  # a group without a stored formation leaves no trace in FILE: not judged either
    elif source != "none":
        same("--seed-from", source, at("inputs", "records", "from"))
        same("--seed-max", value("--seed-max", default["seed_max"]), at("inputs", "records", "max"))
    if battle is None:
        if settings["place_when"] == "needed" and on_squares and value("--lower-formations") != "off":
            off.append("--lower-formations: give off, the history store of the other machine is another")
        if at("stages", unit, "lower") is not missing:
            off.append("FILE tried formations of lower stages: make it again with --lower-formations off")
        ended = at("inputs", "ended_hires")  # there only when a hire had ended
        want = "none" if ended is missing else ",".join(map(str, ended)) if isinstance(ended, list) else None
        if settings["place_when"] == "needed" and value("--ended-hires") != want:
            off.append("--ended-hires: give the ended_hires of FILE's inputs, or none when it has none")
        # R2 has let auto@DATE pass only. The date decides the daily buff, and the ended hires unless they are given. FILE has the
        # buff that was played, not the date: a line without one fits any.
        if at("inputs", "regular_line") is not True or at("inputs", "buff", "mode") != "none":
            off.append("--buff-date: FILE does not have the date")
    else:
        form = re.fullmatch(r"[0-9]+(?::([0-9]+))?", battle)
        if form is None:
            off.append("--battle: not GROUP or GROUP:RULE")
        else:
            same("the rule of --battle", int(form[1] or 0), at("stages", unit, "rule"))
        same("--battle-kind", value("--battle-kind", "battle"), at("inputs", "battle", "kind"))
        same("--std-level", value("--std-level", 0), at("inputs", "battle", "std_level"))
        field = at("inputs", "battle", "field")
        same("--battle-field", None if value("--battle-field") == "1" else value("--battle-field"),
             None if field is missing else field)
    return off


def same_defaults(top, commit):
    """not_covered() has read the defaults of this checkout; the PC runs `commit` of the tree `top`. Raises unless the
    files they come from are the same in both."""
    there = dict(line.split("\t")[::-1] for line in git(top, "ls-tree", commit, "--", *DEFAULTS_FROM).splitlines())
    off = []
    for rel in DEFAULTS_FROM:
        data = (ROOT / rel).read_bytes() if (ROOT / rel).is_file() else None
        here = None if data is None else hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()  # git's name for it
        if here != (there[rel].split()[2] if rel in there else None):
            off.append(rel)
    if off:
        raise PcError(f"the standing decision for overlap canaries does not cover this run: {', '.join(off)} of the tree "
                      "differ from this checkout, whose defaults were compared. It needs --decided with the maintainer's "
                      "words and --decided-on YYYY-MM-DD (R1)", 4)


def decided(args, kind, canary, base):
    """R1: a search is somebody's decision. Returns the words and the day, for the ticket. `canary` is
    overlap_file()'s."""
    given = args.decided, args.decided_on
    if kind != "search":
        return given
    if given == (None, None) and (canary or "").startswith("overlap=") and not args.unchecked:
        manifest = base / pc_remote.HOT / "igame" / "manifest.json"  # every module with an overlap canary plays this one
        pack = hashlib.sha256(manifest.read_bytes()).hexdigest()[:16] if manifest.is_file() else None
        off = not_covered(args.command[0], args.command[1:], base / canary.partition("=")[2], pack)
        if not off:
            return OVERLAP_DECIDED
        raise PcError(f"the standing decision for overlap canaries does not cover this run: {'; '.join(off[:6])}"
                      f"{f' and {len(off) - 6} more' if len(off) > 6 else ''}. It needs --decided with the maintainer's "
                      "words and --decided-on YYYY-MM-DD (R1)", 4)
    if args.decided is None or len(args.decided.strip()) < 10 or args.decided_on is None:
        raise PcError("a search needs --decided with the maintainer's words (10 characters or more) and "
                      "--decided-on YYYY-MM-DD (R1)", 4)
    if not is_day(args.decided_on):
        raise PcError("--decided-on is not a date YYYY-MM-DD (R1)", 4)
    return given


def to_pc(arguments, cwd, base):
    """The arguments with each path into this machine's work folders (below `base`) as the run tree names it, and
    those paths relative to `base`. They are typed as they are valid in `cwd`; links are not followed."""
    out, found = [], []
    for before, a in zip([None, *arguments], arguments):
        if before == "--lever" or a.startswith("--lever="):  # an upgrade, whose text may hold slashes
            out.append(a)
            continue
        head, _, value = a.partition("=") if a.startswith("--") and "=" in a else ("", "", a)
        rel = posixpath.relpath(posixpath.abspath(posixpath.join(cwd, value)), base) if value else ""
        if "/" in value and not value.startswith("~") and rel.split("/")[0] in pc_remote.WORK_FOLDERS:
            found.append(rel)
            a = (f"{head}=" if head else "") + TO_ROOT + rel
        out.append(a)
    return out, found


def stays_inside(name, argument):
    """R3. A path argument may name something in the run tree or in the work folders, as seen from the run tree."""
    value = argument.partition("=")[2] if argument.startswith("--") and "=" in argument else argument  # as to_pc() reads it
    if value.startswith(("/", "~")):
        return False
    if ".." not in value.split("/"):
        return True
    place = posixpath.normpath(f"{pc_remote.CLONE}/.claude/worktrees/run-{name}/{value}").split("/")
    return place[:4] == [pc_remote.CLONE, ".claude", "worktrees", f"run-{name}"] or place[0] in pc_remote.WORK_FOLDERS


def state_key(digests):
    """A name for one state of the code: the three digests and the lockfile."""
    return hashlib.sha256("\n".join(f"{k} {digests[k]}" for k in sorted(digests)).encode()).hexdigest()[:16]


def row_digests(row, digests, tree):
    """`digests` with the row's own `code` in `tree`: what the record of that row is tied to."""
    files = MODULES[row].get("code", ())
    if not files:
        return digests
    text = "".join(f"{rel} {hashlib.sha256((Path(tree) / rel).read_bytes()).hexdigest()}\n" for rel in files)
    return {**digests, "row": hashlib.sha256(text.encode()).hexdigest()[:16]}


def agreed(args, kind, row, digests, tree):
    """R13: a search needs the record that the PC replays the recorded battles exactly, a batch also its row's canary."""
    if kind != "search":
        return
    records, key = paths.work_dir("pc-runs") / "records", state_key(digests)
    if not (records / f"parity-{key}.json").is_file():
        raise PcError(f"no parity record for this state of the code, {key} (R13; scripts/pc.py parity)", 6)
    key = state_key(row_digests(row, digests, tree))
    if args.canary or args.unchecked or (records / f"{record_stem(row)}-{key}.json").is_file():
        return
    maker = next((name for name, other in MODULES.items() if row in other.get("shows", ())), None)
    if maker:
        raise PcError(f"no record of {row} for this state of the code, {key}: `{maker} check --acct NAME --date D` on "
                      "the PC first, whose fetch writes it, or --unchecked (R13)", 6)
    raise PcError(f"no canary record of {row} for this state of the code, {key}: --canary with one unit first, "
                  "or --unchecked (R13)", 6)


def write_record(stem, digests, **facts):
    """R13's evidence: `stem` (parity, or record_stem() of a row) was shown for this state of the code."""
    pc_remote.write_json(records_folder() / f"{stem}-{state_key(digests)}.json", {"digests": digests, **facts})


def records_folder():
    folder = paths.ensure_outside_repo(paths.work_dir("pc-runs") / "records")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def gate_key(tree, base, files, arguments, patterns):
    """A name for everything that decides what a gate on the PC says. `tree` and `base` are tree ids, `files` is the
    manifest of `patterns` (mac_manifest())."""
    inputs = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    return hashlib.sha256(json.dumps({"version": 1, "tree": tree, "base": base, "inputs": inputs,
                                      "arguments": list(arguments), "patterns": list(patterns)},
                                     sort_keys=True).encode()).hexdigest()[:16]


def no_record(pc, args, inputs):
    """Why the gate may read other files than `inputs` lists, or None. The comparison leaves out what a run that is not
    fetched wrote, and tells only how many of those files this machine has too; `look` counts every file of such a run,
    those outside the scope included, so a gate may go without a record that it could have had. Not seen: a file that
    only the PC has, written by such a run and again by a later one that was fetched and held."""
    for given, option in ((args.beside, "--beside"), (args.after, "--after")):
        if given:
            return f"with {option} a search may write files that the gate reads"
    wrote = sum(pc.call("look", name=r["name"])[0]["new_files"] for r in pc.call("runs")[0]["runs"] if not r["fetched"])
    wrote = max(wrote, len(inputs.files) - inputs.total)
    return f"{wrote} files of runs not fetched (fetch or drop them first)" if wrote else None


def refuse_unrecorded(reason):
    if reason:
        raise PcError(f"no record could be kept: {reason}; nothing was started (--recorded)", 4)


def note_gate(run, code, facts, scrub):
    """A gate ended with `code`: write the record of its key, or remove it when the code is not 0. `facts` are
    verdict()'s. A pass writes nothing when no_record() had a reason (the ticket's `unrecorded`); a failure counts all the
    same. A ticket that an older pc.py made may have no key."""
    ticket = run.ticket
    if "key" not in ticket:
        return
    file = records_folder() / f"gate-{ticket['key']}.json"
    if code:
        file.unlink(missing_ok=True)
    elif not ticket.get("unrecorded"):
        pc_remote.write_json(file, {
            "key": ticket["key"], "run": run.name, "day": f"{datetime.datetime.now(datetime.timezone.utc):%Y-%m-%d}",
            "tree": ticket["trees"][0], "commit": ticket["commit"], "base": ticket["trees"][1],
            "collected": ticket["collected"], "passed": facts["passed"], "skipped": facts["skipped"],
            "lines": [scrub(line) for line in facts["lines"]]})


def overlap_file(canary, base):
    """`overlap=FILE` with FILE relative to `base`, as the ticket keeps it; any other canary as it is."""
    how, _, file = (canary or "").partition("=")
    if how != "overlap":
        return canary
    rel = posixpath.relpath(posixpath.join(os.getcwd(), file), base)
    if rel.split("/")[0] not in pc_remote.WORK_FOLDERS or not (base / rel).is_file():
        raise PcError("--canary overlap=FILE names no file in the work folders of this machine", 4)
    return f"overlap={rel}"


def new_result(row_name, typed, base):
    """R3 for the `--out` of a climb, a Dream Hunt search or a charm study: a new file, where `fetch` places the results of the row."""
    rel = posixpath.relpath(posixpath.abspath(posixpath.join(os.getcwd(), option(typed, "--out")[0] or "")), base)
    adopt = MODULES[row_name]["adopt"]
    if pc_remote.classify(rel, adopt) != "adopt" or not rel.endswith(".json"):
        places = " or ".join(dict.fromkeys(f"{pattern.split('/')[1]}/" for pattern in adopt))
        raise PcError(f"--out is a .json file below {places} of a work folder (R3)", 4)
    if option(typed, "--search") == ["charms"] and rel.split("/")[1] != "studies":
        raise PcError("the --out of a charm study lies below studies/ of a work folder: below modes/ it would count as a "
                      "real result (R3)", 4)
    if (base / rel).exists():
        raise PcError("the --out file is there already, and a result never takes the place of another: give it a new "
                      "name (R3)", 4)


def floor_to_play(base, arguments):
    """R13 for a canary of `tools.modes dura` or `legend-trial` with `--carry`, which skips a floor that is saved: without a battle nothing
    could be compared."""
    own = split_off(arguments)[0]
    if "--carry" not in own:
        return
    tower, floor = (int(option(own, name)[0]) for name in ("--tower", "--from-floor"))
    file = f"modes/{option(own, '--acct')[0]}/{own[0]}-{option(own, '--date')[0]}-t{tower}-f{floor}.json"
    if any((base / work / file).is_file() for work in pc_remote.WORK_FOLDERS):
        raise PcError(f"floor {floor} of tower {tower} is saved for this day, and --carry may play no battle there, so the "
                      "canary could not pass: name a floor without a file, or leave --carry out (R13)", 4)


def floors_of(arguments):
    """The files that a run of `tools.modes dura` or `legend-trial`, or of tools.floor_teams, may write, for the ticket:
    pc_remote.same_floors(). An `--out-dir` is not looked at: two runs of tools.floor_teams on one floor never go together."""
    if arguments[0] in FLOOR_TEAMS_MODES and option(arguments, "--floors"):
        a, _, b = option(arguments, "--floors")[0].partition("-")
        return {"file": f"modes/{option(arguments, '--acct')[0]}/floor-teams-{arguments[0]}-{option(arguments, '--date')[0]}-"
                        f"t{int(option(arguments, '--tower')[0])}-f", "from": int(a), "to": int(b or a)}
    own = split_off(arguments)[0]
    first, last = ([int(v) for v in option(own, name) if re.fullmatch("[0-9]+", v or "")] for name in ("--from-floor", "--to-floor"))
    return {"file": f"modes/{option(own, '--acct')[0]}/{own[0]}-{option(own, '--date')[0]}-t{int(option(own, '--tower')[0])}-f",
            "from": min(first, default=0), "to": max(last, default=None)}


def owner_named(base, row, arguments):
    """R10 for a row that reads the saved stage results: accounts.json, which never travels, may say whose the ones without
    an account are (`unlabelled`). Without it the PC would count them for the account of the run."""
    who, uid = option(arguments, "--acct"), option(arguments, "--uid")
    for work in pc_remote.WORK_FOLDERS:
        folder = base / work / "keys"
        try:
            owner = next((name for name, entry in accounts.settings(folder).items() if entry.get("unlabelled")), None)
            named = owner is None or owner in who or str(accounts.load(folder)[owner]) in uid
        except accounts.AccountError as e:
            raise PcError(f"{e} (R10)", 6) from None
        if not named:
            raise PcError(f"accounts.json marks another account than the one named as the owner of the saved results without "
                          f"an account, and it does not travel: {row} on the PC would count them for the named one. Run it on "
                          "this machine, or name that account (R10)", 6)


def nothing_waits(pc, row):
    """R5 for a row that is `alone`: what a run that is not fetched has written is on the PC and not here, and R10 leaves it
    out, so the run would read other saved results than this machine has."""
    for r in pc.call("runs")[0]["runs"]:
        if not r["fetched"] and pc.call("look", name=r["name"])[0]["new_files"]:
            raise PcError(f"{r['name']} has written files and is not fetched: {row} would read them, and this machine does "
                          "not have them; fetch or drop it first (R5)", 5)


def to_replace(base, row, inputs):
    """{path: sha256} of the files here that a result of the run may replace, as the run's inputs have them."""
    here = pc_remote.scope_files(base, row["replace"])[0]
    return {rel: inputs.files[rel][1] if rel in inputs.files else file_sha(path) for rel, path in here.items()}


def do_start(pc, args, say):
    name, module, arguments = args.name, args.command[0], args.command[1:]
    kind = module_kind(module, arguments, args.canary)
    row_name = row_of(module, arguments)
    row = MODULES[row_name]
    typed, base, scope = arguments, mac_base(), [*SIM_INPUTS, *row.get("inputs", ()), *args.needs]
    if row.get("alone") and args.after:
        raise PcError(f"{row_name} waits behind no other run, whose results it would read before this machine has them: "
                      "leave --after out (R5)", 4)
    canary = overlap_file(args.canary, base)
    words, day = decided(args, kind, canary, base)
    arguments, named = to_pc(typed, os.getcwd(), str(base))
    for a in arguments:
        if not stays_inside(name, a):
            raise PcError(f"an argument leads out of the run's folders: {q.clean(a)} (R3); name the work "
                          "folders as they are on this machine", 4)
    for a in args.adopt:
        if not pc_remote.safe(a.replace("*", "x")) or a.split("/")[0] not in pc_remote.WORK_FOLDERS:
            raise PcError("--adopt is a pattern below afk-work/ or afk-work-hotupdate/ (R3)", 4)
    if row_name in ("tools.modes dream-realm", "tools.modes dream-hunt", "tools.primal climb") and kind == "search":
        new_result(row_name, typed, base)
    if row_name in FLOOR_ROWS and canary:
        floor_to_play(base, typed)
    active = room(pc, name, args.after)
    if row.get("alone"):
        owner_named(base, row_name, typed)
        nothing_waits(pc, row_name)
    facts = pc.call("info", tests=tests_root(pc.config))[0]
    quiet(facts, active, args.busy_ok)
    top, commit = clean_tree(args.tree)
    if (words, day) == OVERLAP_DECIDED:
        same_defaults(top, commit)
    pack = row["pack"]
    if pack == "hot" and not (base / pc_remote.HOT).is_dir():
        raise PcError("this machine has no hot-update work folder (R9)", 6)
    loose = [rel for rel in named if (base / rel).exists()
             and not (pc_remote.in_scope(rel, scope) and pc_remote.allowed(rel))]
    if loose:
        raise PcError(f"{len(loose)} arguments name files of the work folders that are not kept in step with the PC "
                      "(R10; --needs PATTERN)", 6, "\n".join(loose))
    reads = row_name in FORMATION_ROWS or row_name in FLOOR_ROWS and "--records" in split_off(typed)[0]
    if reads and formations_file("stale"):
        raise PcError("the file of the stored record formations is not what the history store gives now (R16; "
                      "scripts/pc.py inputs --push)", 6)
    inputs = in_step(pc, scope, "".join(f" --needs {shlex.quote(n)}" for n in scope[len(SIM_INPUTS):]))
    able(facts)
    digests = mac_digests(top)
    agreed(args, kind, row_name, digests, top)
    if getattr(args, "dry", False):
        say(f"dry: {name} passed every check of a start; no run, ticket, code or input was sent")
        return 0
    if send_code(pc, top) != commit:
        raise PcError("the tree's HEAD changed during the checks (R8)", 6)
    ticket = {"name": name, "kind": kind, "module": module, "row": row_name, "arguments": arguments, "commit": commit,
              "digests": {"mac": digests}, "inputs": inputs.total, "patterns": scope,
              "workers": args.workers, "decided": words, "decided_on": day,
              "adopt": [*row["adopt"], *args.adopt], "audit": args.audit, "unchecked": args.unchecked,
              "canary": canary, "pack": pack, "after": args.after, "uv": pc.config["uv"]}
    shows = [*row.get("shows", ()), *([row_name] if canary and "code" in row else [])]  # a canary's record is the row's own
    if shows:
        ticket["shown"] = {other: row_digests(other, digests, top) for other in shows}
    if kind == "search" and "spool" in row["canary"]:
        ticket["cross"] = REPLAYED
    if kind == "search" and row_name in (*FLOOR_ROWS, "tools.floor_teams"):
        ticket["floors"] = floors_of(typed)
    if kind == "search" and canary == "twice":
        ticket.update(twice=SECOND_WORKERS, machine=list(row["machine"]))
    prepare(pc, ticket, inputs)
    if "replace" in row:
        pc_remote.write_json(paths.work_dir("pc-runs") / name / "replace.json", to_replace(base, row, inputs))
    rewritten = sum(a != b for a, b in zip(typed, arguments))
    if rewritten:
        say(f"paths: {rewritten} arguments rewritten to the PC's work folders")
    begin(pc, name, 1, say)


def room(pc, name, after, gate=False, beside=False):
    """R4 and R5: the name is free, and so is the PC, or the run may wait or begin beside. Returns the active runs. Nor
    may the run root lead elsewhere (Here.guard())."""
    pc.guard()
    pc.refuse_unsorted()
    mine = paths.work_dir("pc-runs") / name
    far = pc.call("runs")[0]
    entry = next((r for r in far["runs"] if r["name"] == name), None)
    if not re.fullmatch(pc_remote.NAME, name) or name == "records" or (entry and entry["attempt"]) \
            or (mine.exists() and not (entry and not entry["attempt"])):
        raise PcError("the name is used, or is not 3 to 41 of a-z, 0-9 and - (R4)", 4)
    active = {k: v for k, v in far["active"].items() if k != name}  # a start that was cut may be given again
    try:
        pc_remote.refuse_a_second_run(active, after, gate, beside)
    except pc_remote.Refused as e:
        raise PcError(f"{e} (R5)", e.code) from None
    return active


def quiet(facts, active, busy_ok):
    """R7. The processes of `test` calls are ours, so they are taken off the load."""
    load = facts["load"] - facts["tests"]
    if load > MAX_LOAD and not active and not busy_ok:
        raise PcError(f"the PC is busy with something else, load {load:.1f} (R7; --busy-ok starts anyway)", 5)


def in_step(pc, scope, options=""):
    """R10: the Inputs of `scope`, when the PC has them all and no other: a run reads whole folders."""
    inputs = Inputs(pc, scope)
    away = [f"{rel}: {why}\n" for rel, why in inputs.left if not why.startswith("cannot be followed")]
    if away:
        raise PcError(f"{len(away)} links of the scope lead outside the work folders, to what never travels or in "
                      "a loop: a run here reads through them, the PC cannot (R10; the log names them)", 6, "".join(away))
    wanted = " --push" * bool(inputs.send) + " --prune" * bool(inputs.pc_only)
    if wanted:
        raise PcError(f"{inputs.line()} (R10; scripts/pc.py inputs{wanted}{options})", 6)
    return inputs


def able(facts):
    """R11."""
    memory = facts["memory_free"]
    for bad, why in ((not facts["spool_only"], "the PC's history folder has no SPOOL_ONLY marker (scripts/pc.py init)"),
                     (facts["disk_free"] < MIN_DISK, "less than 20 GB of disk is free on the PC"),
                     (memory is not None and memory < MIN_MEMORY, "less than 12 GB of memory is free on the PC")):
        if bad:
            raise PcError(f"{why} (R11)", 6)


def packed_manifest(files):
    return gzip.compress(json.dumps(files).encode("ascii"))


def prepare(pc, ticket, inputs):
    """R9 and the ticket, on both sides; R10 once more, with the manifest that `inputs` compared."""
    ticket.update(pc.call("prepare", packed_manifest(inputs.files), timeout=CODE_TIMEOUT, ticket=ticket)[0])
    mine = paths.work_dir("pc-runs") / ticket["name"]
    mine.mkdir(parents=True, exist_ok=True)
    pc_remote.write_json(mine / "ticket.json", ticket)


def begin(pc, name, attempt, say):
    """Anchor an attempt and wait until its runner shows up; if it does not, see to it that it never begins."""
    try:
        weak = pc.anchor(name, attempt)
        end, pauses = time.monotonic() + START_WAIT, iter(START_FIRST)
        while (seen := pc.call("look", name=name)[0])["attempt"] < attempt or not seen["runner"]:
            if time.monotonic() > end:
                raise PcError(f"no runner showed up within {START_WAIT} s; the attempt is stopped")
            time.sleep(next(pauses, START_EVERY))
    except PcError:
        pc.call("stop", name=name, attempt=attempt)
        raise
    say(state_line(name, seen))
    if weak:
        say(weak)


def duration(seconds):
    minutes, s = divmod(int(seconds), 60)
    return f"{minutes // 60}:{minutes % 60:02}:{s:02}" if minutes >= 60 else f"{minutes}:{s:02}"


def state_line(name, seen):
    state, took = seen["state"], duration(seen["seconds"])
    text = {"queued": f"queued behind {seen['after']}" if seen["after"] else "queued", "running": f"running for {took}",
            "ended": f"ended, exit {seen['exit']} after {took}", "died": f"died after at most {took}",
            "stopped": "stopped"}[state]
    return f"{name}: attempt {seen['attempt'] or 1} {text}"


def clean(seen):
    return seen["state"] == "ended" and seen["exit"] == 0


def counted(reply):
    """The numbers of --audit; an archive that was packed before the third one was counted has two."""
    return "{} files, {} in scope".format(*reply["read"]) + (f", {reply['outside'][0]} outside" if "outside" in reply else "")


def do_look(pc, args, say):
    seen = pc.call("look", name=args.name)[0]
    say(state_line(args.name, seen))
    read = f"; inputs read: {counted(seen)}" if "read" in seen else ""
    say(f"processes: {seen['processes']}; new files: {seen['new_files']}{read}")
    for line in seen["log"]:
        say("  " + q.clean(pc.scrub(line)))
    return (11 if seen["exit"] else 0) if seen["state"] == "ended" else LOOK_CODE[seen["state"]]


def until_over(pc, name, every, most=None):
    end = time.monotonic() + most if most is not None else math.inf
    while (seen := pc.call("look", name=name)[0])["state"] in ("queued", "running") and time.monotonic() < end:
        time.sleep(min(every, max(end - time.monotonic(), 0)))
    return seen


def do_wait(pc, args, say):
    until_over(pc, args.name, args.every, args.max)
    return do_look(pc, args, say)


def do_stop(pc, args, say):
    wrong = pc.stopping(args.name)
    mark = pc.mark_unsorted(args.name) if wrong else None
    answer = pc.call("stop", name=args.name)[0]
    done, left = answer["stopped"], answer.get("left") if "here" in pc.config else None
    seen = pc.call("look", name=args.name)[0]
    say(state_line(args.name, seen) + ("" if done else "; nothing to stop"))
    if mark and (seen["state"] == "ended" or not pc_remote.last_run(mark.parent)):  # it ended by itself, or never ran
        mark.unlink()
    if left:
        say(left_line(args.name, left))
    if wrong:
        say(f"{wrong}; the run could write there past every guard of `fetch`: look what it changed, then "
            "take it away; every other command is refused until then")
    return 1 if left else 0


def do_resume(pc, args, say):
    begin(pc, args.name, pc.call("resume", name=args.name)[0]["attempt"], say)


def do_runs(pc, args, say):
    if args.local:
        folder = paths.work_dir("pc-runs")
        tickets = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*/ticket.json"))
                   if not (p.parent / "fetched").exists()]
        rows = [describe(t) + live_note(t["name"]) for t in tickets]
        say(f"pc runs not fetched: {len(rows)}")
    else:
        rows, before = [], None
        for r in pc.call("runs")[0]["runs"]:
            state = f"ended, exit {r['exit']}" if r["state"] == "ended" else r["state"]
            if r["fetched"]:
                ledger = paths.work_dir("pc-runs") / r["name"] / "fetch.json"
                failed = r["fetched"] == "fetched" and ledger.is_file() and \
                    json.loads(ledger.read_text(encoding="utf-8")).get("code")
                cut = r["fetched"] == "fetched" and r["kind"] == "search" and not clean(r)
                state = r["fetched"] + (f", partial ({state.removeprefix('ended, ')})" if cut else
                                        ", check failed" if failed else "")
            else:
                state += live_note(r["name"], r)
            gap = f"; gap {duration(max(r['began'] - before, 0))}" if r["began"] and before else ""
            rows.append(f"{describe(r)}; {state}{gap}")
            before = r["ended"] or before
        if not rows:
            say("no runs")
    if len(rows) > 10:
        say(f"{len(rows) - 10} older runs not shown")
    for row in rows[-10:]:
        say(row)


class Results:
    """What comes back of one run, in `WORK/pc-runs/<name>/`: an archive, and a ledger of the pieces that are here."""

    def __init__(self, pc, name, what, ledger):
        self.pc, self.name, self.what = pc, name, what
        self.folder = paths.work_dir("pc-runs") / name
        if not re.fullmatch(pc_remote.NAME, name) or not (self.folder / "ticket.json").is_file():
            raise PcError(f"no ticket of {q.clean(name)} on this machine", 2)
        self.ticket = pc_remote.ticket_of(self.folder)
        self.base = mac_base()
        file = self.folder / "replace.json"  # to_replace(); most rows have none
        self.replace = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
        self.archive, self.ledger_file = self.folder / f"{ledger}.tar.gz", self.folder / f"{ledger}.json"
        try:
            self.ledger = json.loads(self.ledger_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.ledger = {}

    def note(self, **more):
        self.ledger.update(more)
        pc_remote.write_json(self.ledger_file, self.ledger)

    def bring(self):
        """Download the archive, going on after the last piece that is here, and check it as a whole."""
        self.packed = self.pc.call("pack", timeout=CODE_TIMEOUT, name=self.name, what=self.what,
                                   again=self.ledger.get("damaged", False))[0]
        if self.ledger.get("sha256") != self.packed["sha256"]:
            # battles of an earlier attempt that are merged and not checked yet stay owed: do_spool()
            self.ledger = {"sha256": self.packed["sha256"], "chunks": [], "owed": self.ledger.get("owed", {})}
        chunks = self.ledger["chunks"]
        self.archive.touch()
        with open(self.archive, "r+b") as f:
            for i, sha in enumerate(chunks):
                if hashlib.sha256(f.read(pc_remote.CHUNK)).hexdigest() != sha:
                    del chunks[i:]
                    break
            f.seek(min(len(chunks) * pc_remote.CHUNK, self.packed["size"]))
            f.truncate()
            for n in range(len(chunks), math.ceil(self.packed["size"] / pc_remote.CHUNK)):
                data = self.chunk(n)
                f.write(data)
                f.flush()
                chunks.append(hashlib.sha256(data).hexdigest())
                self.note()
            f.seek(0)
            whole = hashlib.file_digest(f, "sha256").hexdigest()
        if whole != self.packed["sha256"]:
            self.note(chunks=[])
            raise Damaged("the archive is not the one the PC made; fetch again")

    def chunk(self, n):
        def once():
            return self.pc.call("chunk", timeout=LINK_TIMEOUT, name=self.name, what=self.what, n=n)[1]
        try:
            return once()
        except Damaged:
            return once()

    def members(self, tar):
        """The members, all of them acceptable: plain files, announced, of a class that may come back."""
        inside = tar.getmembers()
        for m in inside:
            if self.what == "results" and re.fullmatch(pc_remote.RUN_FILE, m.name) and m.isreg():
                continue
            fine = m.isreg() and m.name in self.packed["members"] and pc_remote.safe(m.name)
            if not fine or pc_remote.classify(m.name, self.ticket["adopt"]) not in \
                    (("spool",) if self.what == "spool" else ("adopt", "held")):
                raise PcError("the PC's archive holds a member that is refused; nothing was placed", detail=repr(m.name))
        return inside

    def verified(self, m, data):
        return [len(data), hashlib.sha256(data).hexdigest()] == self.packed["members"][m.name]

    @contextlib.contextmanager
    def placing(self):
        """One hand at a time in the places of this run's files: `live` and `fetch` may run beside each other."""
        with open(self.folder / "place.lock", "a", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def aside(self, target):
        return target.parent / f"{pc_remote.NEW}{self.name}-{target.name}.old"

    def put_back(self, rel):
        """End what take_aside() began, also when that process was killed: the file goes back to its place, or, when
        that has another one now, to `replaced/`."""
        target = self.base / rel
        aside = self.aside(target)
        if not os.path.lexists(aside):
            return
        try:
            if aside.is_symlink():
                os.symlink(os.readlink(aside), target)
            else:
                os.link(aside, target)
            aside.unlink()
        except FileExistsError:
            if not aside.is_symlink() and target.is_file() and os.path.samefile(aside, target):
                aside.unlink()
                return
            kept = self.folder / "replaced" / ("link" if aside.is_symlink() else file_sha(aside)[:12]) / rel
            kept.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(aside, kept)

    def put_first_back(self, rel):
        """Whether the file that lay at `rel` when the run began (replace.json) is back there from `replaced/`: not over a
        file that somebody has written since."""
        sha, target = self.replace.get(rel) or "", self.base / rel
        kept = self.folder / "replaced" / sha[:12] / rel
        if not sha or not kept.is_file() or file_sha(kept) != sha:
            return False
        try:
            os.link(kept, target)
        except FileExistsError:
            if target.is_symlink() or not target.is_file() or not os.path.samefile(kept, target):  # else a drop was killed here
                return False
        kept.unlink()
        return True

    def take_aside(self, rel, sha):
        """Move the file at `rel` to aside() if its bytes have `sha`. They are looked at again after the move: what
        somebody else wrote in between goes back."""
        target = self.base / rel
        aside = self.aside(target)
        try:
            if sha is None or target.is_symlink() or file_sha(target) != sha:
                return False
            os.rename(target, aside)
        except OSError:  # it is gone, or no file
            return False
        if aside.is_symlink() or file_sha(aside) != sha:
            self.put_back(rel)
            return False
        return True

    def adopt(self, m, data, placed=None, before=None):
        """Put a result in its place, never over another one: `adopted`, `same` or `held`. `placed` is the sha256 of
        what `live` put there for this run: while the place still has it, or what replace.json names, it is `replaced` and
        kept in `replaced/`, unless KEEPS says that the one here is better.
        `before` gets the file that will be linked to the place, before it is written and again when it is whole."""
        target = self.base / m.name
        folder = paths.ensure_outside_repo(target.parent)
        if not pc_remote.may_hold(self.base, target) or not pc_remote.allowed(m.name):
            return "held"
        folder.mkdir(parents=True, exist_ok=True)
        new = folder / f"{pc_remote.NEW}{self.name}-{os.getpid()}"
        with self.placing():
            self.put_back(m.name)
            if before:
                before(new)
            try:
                write_file(new, m, data)
                if before:
                    before(new)
                try:
                    os.link(new, target)  # fails when the name is taken
                    return "adopted"
                except FileExistsError:
                    if target.is_file() and target.read_bytes() == data:
                        return "same"
                better = KEEPS.get(ticket_row(self.ticket))
                if better and target.is_file() and better(target.read_bytes(), data):
                    return "held"
                if not any(self.take_aside(m.name, sha) for sha in (placed, self.replace.get(m.name))):
                    return "held"
                try:
                    os.link(new, target)
                    return "replaced"
                except FileExistsError:  # written by somebody else just now
                    return "held"
                finally:
                    self.put_back(m.name)
            finally:
                new.unlink(missing_ok=True)


def file_sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_file(path, member, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (member.mtime, member.mtime))


def live_ledger(name):
    """What is noted of a run: {relative path: sha256} for each of `files` (placed by `live`), `same`, `held`, and
    `fetched` (placed by `fetch`; only a suspect run looks at it), and in `stamps` the PC's pc_remote.file_stamp()."""
    try:
        ledger = json.loads((paths.work_dir("pc-runs") / name / "live.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        ledger = {}
    return {kind: ledger.get(kind, {}) for kind in ("files", "same", "held", "fetched", "stamps")}


def journal_line(rel, sha, new):
    return json.dumps([rel, sha, new.stat().st_ino if new.exists() else None, new.name]) + "\n"


def live_settle(run):
    """Read the ledger of `run`, under live_lock(), and finish what a `live` or a `fetch` that was killed had begun.
    live-placing.jsonl, and fetch-placing.jsonl of a `fetch`, have two lines for each file: the name it is written under,
    and, before it is linked to its place, its inode too: a file there with that inode and those bytes is the one that
    was placed."""
    with run.placing():  # to the end: a `fetch` may be writing its journal beside this
        run.ledger, journals = live_ledger(run.name), []
        for rel in run.ledger["files"]:
            run.put_back(rel)
        for file, kind in (("live-placing.jsonl", "files"), ("fetch-placing.jsonl", "fetched")):
            journal = run.folder / file
            if not journal.exists():
                continue
            journals.append(journal)
            for line in journal.read_text(encoding="utf-8").splitlines():
                try:
                    rel, sha, inode, new = json.loads(line)
                except ValueError:  # cut in the middle of the line, so before the file was placed
                    continue
                run.put_back(rel)
                target = run.base / rel
                if target.is_file() and not target.is_symlink() and target.stat().st_ino == inode \
                        and file_sha(target) == sha:
                    if kind == "files":
                        for noted in run.ledger.values():
                            noted.pop(rel, None)
                    run.ledger[kind][rel] = sha
                (target.parent / new).unlink(missing_ok=True)  # the name is this run's, and nobody else is placing()
        if journals:
            run.note()
        for journal in journals:
            journal.unlink()


def live_count(ledger):
    """(how many of the files that `live` placed or found are on the disk, how many are gone)."""
    base, noted = mac_base(), [*ledger["files"], *ledger["same"]]
    here = sum((base / rel).is_file() for rel in noted)
    return here, len(noted) - here


def live_here(ledger):
    here, gone = live_count(ledger)
    return f"{here} files here" + (f", {gone} gone since" if gone else "")


def live_note(name, seen=None):
    """What `runs` adds for a run with live results; `seen` is its entry of the PC, None when nobody asked."""
    ledger = live_ledger(name)
    over = seen and seen["state"] not in ("queued", "running") and not clean(seen)
    how = seen and (f"ended with exit {seen['exit']}" if seen["state"] == "ended" else seen["state"])
    return (f"; live: {live_here(ledger)}" + (f"; {name} {'' if seen['state'] == 'ended' else 'is '}{how}: resume, or "
                                              "fetch --partial" if over else "")) if any(live_count(ledger)) else ""


@contextlib.contextmanager
def live_lock(folder):
    """Hold the run's `live.lock` on this machine. The kernel frees it when its holder dies."""
    with open(folder / "live.lock", "a", encoding="utf-8") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Busy(f"another `live {folder.name}` is at work on this machine", 5) from None
        yield


def live_round(pc, run, tree):
    """One question to the PC, and each file of the answer in its place: (the answer, the counts). The ledger is written
    when the round is over; live-placing.jsonl covers a round that is killed."""
    if pc_remote.ticket_of(run.folder).get("suspect"):  # a `spool` or a `fetch` may have found it out since the last round
        raise PcError(f"{run.name} is suspect: its results are not placed", 1)
    ledger, count = run.ledger, dict.fromkeys(("new", "same", "replaced", "held", "damaged"), 0)
    noted = {**ledger["same"], **ledger["held"], **ledger["files"]}
    have = {rel: [sha, ledger["stamps"].get(rel)] for rel, sha in noted.items()}
    seen, download = pc.call("live", packed_manifest(have), timeout=LINK_TIMEOUT, name=run.name, limit=PART)
    if seen["known"]:
        ledger["stamps"].update(seen["known"])
        run.note()
    if not seen["files"]:
        return seen, count
    code_is_there(run, tree)
    data, journal = memoryview(gzip.decompress(download)), run.folder / "live-placing.jsonl"
    with open(journal, "w", encoding="utf-8", newline="\n") as f:
        try:
            for rel, size, sha, mtime, stamp in seen["files"]:
                piece, data = bytes(data[:size]), data[size:]
                if [len(piece), hashlib.sha256(piece).hexdigest()] != [size, sha]:
                    count["damaged"] += 1  # not noted, so it comes again
                    continue
                if not pc_remote.safe(rel) or not rel.endswith(".json") or \
                        pc_remote.classify(rel, run.ticket["adopt"]) != "adopt":
                    raise PcError("the PC's answer holds a file that is refused; it was not placed", 1, repr(rel))

                def before(new, rel=rel, sha=sha):
                    f.write(journal_line(rel, sha, new))
                    f.flush()
                member = tarfile.TarInfo(rel)
                member.mtime = mtime
                mine = ledger["files"].get(rel)
                result = run.adopt(member, piece, mine, before)
                if result == "held":
                    write_file(run.folder / "live-held" / rel, member, piece)
                kind = result if result == "held" or result == "same" and mine != sha else "files"
                for k in ledger:
                    if k != "fetched" or kind == "files":  # else the file there is still the one that `fetch` placed
                        ledger[k].pop(rel, None)
                ledger[kind][rel], ledger["stamps"][rel] = sha, stamp
                count["new" if result == "adopted" else result] += 1
        finally:
            run.note()
    journal.unlink()  # after an exception it stays, for live_settle()
    return seen, count


def code_is_there(run, tree):
    """R14 for `live`."""
    moved = pc_remote.unequal(run.ticket["digests"]["mac"], mac_digests(tree))
    if moved:
        raise PcError(f"nothing placed: the tree here has other {', '.join(moved)} than the run (R14); again with "
                      "--tree", 1)


def do_live(pc, args, say):
    name, run = args.name, Results(pc, args.name, "results", "live")
    if (run.folder / "fetched").exists():
        if (run.folder / "fetched").read_text(encoding="utf-8").strip() == "dropped":
            raise PcError(f"{name} is dropped", 4)
        if run.ticket.get("suspect"):
            raise PcError(f"{name} is suspect: its results are not placed", 1)
        say(f"live {name}: fetched already")
        return 0
    if run.ticket["kind"] != "search" or run.ticket["canary"]:
        raise PcError(f"{name} is a {'canary' if run.ticket['canary'] else run.ticket['kind']}: only the results of a "
                      "batch come live; fetch it when it is over", 2)
    top = Path(git(args.tree, "rev-parse", "--show-toplevel", code=2))
    end = time.monotonic() + args.max if args.max is not None else math.inf
    with live_lock(run.folder):
        live_settle(run)
        code_is_there(run, top)
        seen, failing, last_look = None, False, False
        while True:
            pause = args.every
            try:
                seen, count = live_round(pc, run, top)
                failing = False
            except PcError as e:
                if (run.folder / "fetched").exists():  # by another session, meanwhile
                    say(f"live {name}: {(run.folder / 'fetched').read_text(encoding='utf-8').strip()} meanwhile")
                    return 0
                if e.code != 3 or args.once:
                    raise
                if not failing:
                    where = "; log: " + write_log(pc.scrub, f"{e}\n{e.detail}\n") if e.detail else ""
                    say(f"live {name}: {e}{where}; asked again every {args.every:g} s")
                failing = True
            else:
                if any(count.values()):
                    said = ", ".join(f"{n} {what}" for what, n in count.items() if n)
                    say(f"live {name}: attempt {seen['attempt'] or 1}: {said}; {live_here(run.ledger)}"
                        + (f"; {seen['writing']} being written" if seen["writing"] else "")
                        + (f"; {seen['left']} more ready" if seen["left"] else ""))
                if seen["left"] and sum(count.values()) > count["damaged"] and time.monotonic() < end:
                    continue
                if seen["state"] not in ("queued", "running"):
                    if last_look or not (seen["left"] or seen["writing"] or count["damaged"]):
                        break
                    last_look, pause = True, pc_remote.SETTLED + 1  # a file written just before the end is ready by then
                    time.sleep(pause)
                    continue
                last_look = False
                if args.once:
                    break
            if time.monotonic() >= end:
                break
            time.sleep(min(pause, max(end - time.monotonic(), 0)))
    here, gone = live_here(run.ledger), live_count(run.ledger)[1]
    if failing or seen["state"] in ("queued", "running"):
        say(f"live {name}: {'no answer' if failing else seen['state']}; {here}")
        return 10
    held, rest = len(run.ledger["held"]), seen["left"] + seen["writing"] + count["damaged"]
    here += (f", {held} held (pc-runs/{name}/live-held)" if held else "") + (f", {rest} not finished" if rest else "")
    if clean(seen):
        say(f"live {name}: ended with exit 0; {here}; scripts/pc.py fetch {name} proves the whole run")
        return 1 if held or rest or gone else 0
    how = f"ended with exit {seen['exit']}" if seen["state"] == "ended" else seen["state"]
    say(f"live {name}: {how}; {here}; scripts/pc.py resume {name}, or fetch {name} --partial")
    return 11 if seen["state"] == "ended" else LOOK_CODE[seen["state"]]


def do_fetch(pc, args, say):
    name, run = args.name, Results(pc, args.name, "results", "fetch")
    if "code" in run.ledger and (run.folder / "fetched").exists():
        for line in run.ledger["lines"]:
            say(line)
        return run.ledger["code"]
    if (run.folder / "fetched").exists():
        raise PcError(f"{name} is dropped", 4)
    kind, row_name = run.ticket["kind"], ticket_row(run.ticket)
    # a plan plays nothing, so it is no canary
    canary, _, mac_file = (kind == "search" and run.ticket["canary"] or "").partition("=")
    seen = pc.call("look", name=name)[0]
    if seen["state"] in ("queued", "running"):
        raise PcError(f"{name} is {seen['state']}", 5)
    if args.partial and (canary or clean(seen)):
        raise PcError("a canary is compared as a whole: resume it, or drop it" if canary else
                      f"{name} ended with exit 0: fetch it without --partial", 2)
    if kind == "search" and not clean(seen) and not args.partial:
        say(f"{state_line(name, seen)}: not fetched (scripts/pc.py resume {name}, or "
            f"{f'drop {name}' if canary else f'fetch {name} --partial'})")
        return 1
    how = f"ended with exit {seen['exit']}" if seen["state"] == "ended" else seen["state"]
    head = f"fetch {name}{f' (partial, {how})' if args.partial and kind == 'search' else ''}"
    run.bring()
    packed, count = run.packed, dict.fromkeys(("adopted", "same", "held", "broken"), 0)
    moved = []
    shows = MODULES.get(row_name, {}).get("shows", {})
    if packed["members"] or canary or shows and clean(seen):
        top = Path(git(args.tree, "rev-parse", "--show-toplevel", code=2))
        moved = pc_remote.unequal(run.ticket["digests"]["mac"], mac_digests(top))
    passed, crossed, merged, twins = not canary, "", None, []
    if canary == "spool" and not moved:
        merged = merge_spool(pc, args.name)
        passed, crossed = replay(pc, merged)
        crossed += "; the run is suspect" if merged.ticket.get("suspect") else ""
        run.ticket = merged.ticket
    elif canary == "twice" and not moved:
        passed, crossed = second_pass(pc, run)
        crossed += "; the run is suspect" if run.ticket.get("suspect") else ""
    checked = None  # what the PC found for a run that is no canary: its files may be here already, from `live`
    if kind == "search" and not canary and clean(seen) and run.ticket.get("cross"):
        checked = replay(pc, run)
    suspect, back = kind == "search" and run.ticket.get("suspect"), ""
    if any((run.folder / f).exists() for f in ("live.json", "live-placing.jsonl", "fetch-placing.jsonl")):
        # A `live` that is at work settles by itself. From a suspect run it must not place more behind this one's back.
        with contextlib.nullcontext() if suspect else contextlib.suppress(Busy), live_lock(run.folder):
            placed = Results(pc, name, "results", "live")
            live_settle(placed)
            if suspect:
                back = withdrawn(placed)
    live, still = live_ledger(name), 0

    def before(new, rel, sha):  # opened for each line, because live_settle() may take the file away between two
        with open(run.folder / "fetch-placing.jsonl", "a", encoding="utf-8", newline="\n") as f:
            f.write(journal_line(rel, sha, new))
    inbox = run.folder / "inbox"
    shutil.rmtree(inbox, ignore_errors=True)  # of a fetch that did not end
    verified, results, last_log, shown = 0, 0, (0, b""), {}
    if args.partial:
        count["broken"] = packed.get("aside", 0)
    with tarfile.open(run.archive, mode="r:gz") as tar:
        for m in run.members(tar):
            data = tar.extractfile(m).read()
            if m.name not in packed["members"]:  # a log, or junit.xml
                n = re.fullmatch(r"run/attempt-(\d+)\.log", m.name)
                if n is None:
                    (run.folder / "junit.xml").write_bytes(data)
                else:
                    last_log = max(last_log, (int(n[1]), data))
                continue
            if not run.verified(m, data):
                continue
            verified += 1
            if canary == "overlap" and posixpath.basename(m.name) == posixpath.basename(mac_file):
                twins.append(data)
            result = "held"
            if m.name.endswith(".json"):
                try:
                    json.loads(data)
                except ValueError:
                    result = "broken"
            if result != "broken" and pc_remote.classify(m.name, MODULES[row_name]["adopt"]) == "adopt":
                results += 1
            if result != "broken" and passed and not moved and pc_remote.classify(m.name, run.ticket["adopt"]) == "adopt":
                if suspect:
                    target = run.base / m.name
                    result = "same" if target.is_file() and target.read_bytes() == data else "held"
                else:
                    result = run.adopt(m, data, live["files"].get(m.name),
                                       lambda new, m=m: before(new, m.name, packed["members"][m.name][1]))
                still += result == "same" and m.name in live["files"]
                result = "adopted" if result == "replaced" else result
            count[result] += 1
            if result in ("held", "broken"):
                write_file(inbox / m.name, m, data)
    if (run.folder / "fetch-placing.jsonl").exists():
        with contextlib.suppress(Busy), live_lock(run.folder):  # else it stays for the next live_settle()
            live_settle(Results(pc, name, "results", "live"))
    if last_log[0]:
        (run.folder / "log.txt").write_bytes(last_log[1])
    empty = canary in KEPT and not results
    total, new, said = len(packed["members"]), sum(packed["folders"].values()), 0
    if canary == "overlap" and not moved and verified == total:
        passed, crossed = same_unit(twins, run.base / mac_file, MODULES[row_name]["machine"])
    if kind == "gate":
        lines, said, facts = verdict(run, seen, args.tree)
        last = lines.pop()
        if new:
            lines.append(f"new files: {new}, not fetched: "
                         + ", ".join(f"{k} {v}" for k, v in sorted(packed["folders"].items())[:6]))
    elif kind != "search":
        lines = [f"fetch {name}: {'' if clean(seen) else how + '; '}log only; new files: {new}, not fetched"]
        if new:
            lines.append("  " + ", ".join(f"{k} {v}" for k, v in sorted(packed["folders"].items())[:6]))
        climbs, text = equal_climbs(last_log[1].decode("utf-8", "replace").replace("\r\n", "\n"))
        if shows and clean(seen):
            from tools import score_pool
            budgets = [int(b) for b in option(run.ticket["arguments"], "--budget")]
            if min(budgets, default=score_pool.CHECK_BUDGET) < score_pool.CHECK_BUDGET:
                climbs, text = set(), f"{text}, but with a budget below {score_pool.CHECK_BUDGET}, the default"
        if shows and moved:
            lines.append(f"no record: the tree here has other {', '.join(moved)} than the run (R14); fetch again with "
                         "--tree")
        for other, needed in shows.items() if not moved else ():
            left = [c for c in needed if c not in climbs]
            if clean(seen) and not left:
                shown[other] = text
            lines.append(f"record of {other}: {text}" if other in shown else f"no record of {other}: {text}"
                         + (f"; not in it: {', '.join(left)}" if climbs else ""))
    elif moved:
        lines = [f"{head}: {verified} of {total} files verified; nothing adopted: the tree here has other "
                 f"{', '.join(moved)} than the run (R14); all are in pc-runs/{name}/inbox; fetch again with --tree"]
    else:
        placed = f"adopted {count['adopted']}, same {count['same']}, held {count['held']}, broken {count['broken']}"
        if canary and not (passed and canary in KEPT):
            placed = "nothing adopted" + ("" if passed else f"; no record; all are in pc-runs/{name}/inbox")
        elif empty:
            placed += "; no record: the run wrote no result"
        placed += f"; {still} were here from live fetches" if still else ""
        label = "second pass" if canary == "twice" else "cross-check"
        lines = [f"{head}: {verified} of {total} files verified; "
                 f"{f'{label}: {crossed}; ' if crossed else ''}{placed}"]
        if merged:
            lines.append(merged.ledger["line"])
        elif packed["spool"][0] and not canary:
            lines.append(f"spool: {packed['spool'][0]} files, {packed['spool'][1] / 1e6:.1f} MB, still on the PC "
                         f"(scripts/pc.py spool {name})")
    if checked:
        lines.append(f"cross-check: {checked[1]}{'; the run is suspect' if suspect else ''}")
    if suspect:
        left = "; the files that the PC still has: scripts/pc.py inputs --prune" if count["held"] and not canary else ""
        lines.append(already_here(run, packed["members"]) + back + left)
    lost = sorted({rel for kind in live.values() for rel in kind} - set(packed["members"]))
    if lost:
        lines.append(f"from live fetches, and not among the run's files: {len(lost)}: {q.clean(', '.join(lost[:5]))}")
    if packed["never"]:
        lines.append(f"never fetched: {len(packed['never'])}: {q.clean(', '.join(packed['never'][:5]))}")
    if "read" in packed:
        lines.append(f"inputs read: {counted(packed)}")
        number, names = packed.get("outside", (0, []))
        file = run.folder / "read-outside.txt"
        file.unlink(missing_ok=True)  # of an earlier fetch
        if names:
            with open(file, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as f:
                f.write("".join(pc.scrub(rel) + "\n" for rel in names))
            more = f" and {number - 1} more" if number > 1 else ""
            lines.append(f"outside: {q.clean(names[0].encode('utf-8', 'replace').decode())}{more} ({file.name})")
    held = count["held"] and canary != "overlap"
    differs = checked and checked[0] is False
    code = 1 if moved or not passed or differs or not clean(seen) or empty or verified < total or held \
        or count["broken"] or packed["never"] or lost else 0
    if kind == "gate":
        lines.append(last)
        code = said or code
    resumed = False
    if verified == total and passed and not moved:
        if canary and not empty:
            write_record(record_stem(row_name), run.ticket.get("shown", {}).get(row_name, run.ticket["digests"]["mac"]),
                         run=name, canary=canary, result=crossed, exit=seen["exit"], files=results or len(twins))
        for other, text in shown.items():
            write_record(record_stem(other), run.ticket.get("shown", {}).get(other, run.ticket["digests"]["mac"]),
                         run=name, canary=None, result=text,
                         exit=seen["exit"])
        gone = close(pc, name, seen["attempt"], packed["attempt"])
        resumed = gone is None
        if not resumed:
            if gone.get("moved"):
                lines[-1] += f"; {gone['moved']} files moved to trash/{gone['n']} on the PC"
            if kind == "gate" and seen["state"] == "ended":
                note_gate(run, code, facts, pc.scrub)
            run.note(lines=lines, code=code)
            (run.folder / "fetched").write_text("fetched\n", encoding="utf-8")
            run.archive.unlink()
    elif verified < total:
        run.note(chunks=[], damaged=True)  # the PC makes a new archive for the next fetch
    if resumed:
        lines.append(f"{name}: resumed since this fetch began: not closed; fetch again when it has ended")
        code = 1
    for line in lines:
        say(line)
    return code


def close(pc, name, seen, packed):
    """End the run on the PC, and what the PC says to it; None when the run was resumed since the fetch looked at
    attempt `seen` or got the files of attempt `packed`."""
    if seen != packed:
        return None
    try:
        return pc.call("shipped", timeout=CODE_TIMEOUT, name=name, attempt=packed)[0]
    except PcError as e:
        if e.code == 5:  # so it says too when another call holds the lock
            now = pc.call("look", name=name)[0]
            if now["attempt"] != packed or now["state"] in ("queued", "running"):
                return None
        raise


def owed(run):
    """{spool file: battles} that are merged and not checked. An older ledger has their number only."""
    noted = run.ledger.get("owed") or {}
    return noted if isinstance(noted, dict) else {"": noted}


def merge_spool(pc, name):
    """A run's battles into the history store, once. The ledger then has the `line` to print, of the last
    `attempt` that had any: a run that was resumed after its spool has new files."""
    run = Results(pc, name, "spool", "spool")
    there = pc.call("pack", timeout=CODE_TIMEOUT, name=name, what="spool")[0]
    if "line" in run.ledger and (there.get("spooled") or not there["members"]):
        return run
    run.bring()
    total, good = len(run.packed["members"]), set()
    store = paths.work_dir("history")
    incoming = store / "incoming" / name
    incoming.mkdir(parents=True, exist_ok=True)
    with tarfile.open(run.archive, mode="r:gz") as tar:
        for m in run.members(tar):
            data = tar.extractfile(m).read()
            if run.verified(m, data):
                good.add(posixpath.basename(m.name))
                write_file(incoming / posixpath.basename(m.name), m, data)
    if len(good) < total:
        run.note(chunks=[], damaged=True)
        raise PcError(f"{name}: {len(good)} of {total} spool files verified; nothing was merged", 1)
    # A sweep must never see half a file, nor a worker's file before the run's first one: rename, `-0` files first.
    first = {f.rpartition("-")[0] for f in good if f.endswith("-0.jsonl")}
    ready = sorted((f for f in good if f.rpartition("-")[0] in first), key=lambda f: (not f.endswith("-0.jsonl"), f))
    # Noted before the merge, by file: after a merge that was cut, a new archive has the same files once more.
    run.note(owed={**owed(run),
                   **{f: sum(1 for _ in pc_remote.battle_lines(incoming / f)) for f in ready}})
    (store / "spool").mkdir(exist_ok=True)
    for file in ready:
        os.replace(incoming / file, store / "spool" / file)
    alone = len(good) - len(ready)
    if not alone:
        incoming.rmdir()
    sweep = subprocess.run([sys.executable, "-m", "tools.history", "--dir", str(store), "sweep"], cwd=ROOT,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if sweep.returncode:
        raise PcError(f"tools.history sweep failed (exit {sweep.returncode}); the files are in history/spool",
                      detail=sweep.stdout + sweep.stderr)
    pc.call("spooled", name=name)
    run.note(attempt=run.packed["attempt"],
             line=f"spool {name}: {total} of {total} files verified, {alone} without their run's first file "
                  f"(history/incoming); {sweep.stdout.strip().splitlines()[-1]}")
    run.archive.unlink()
    return run


def mark_suspect(pc, run):
    pc.call("suspect", name=run.name)
    run.ticket["suspect"] = True
    pc_remote.write_json(run.folder / "ticket.json", run.ticket)


def second_pass(pc, run):
    """What came out when the PC played a `twice` canary a second time (pc_remote.second_pass()): (whether every field of
    every result is equal and one of them is new, the counts as text). Without a new result under a name of its own (a pair),
    all came from the store and nothing was played twice; what the row `replace`s is written by every run, but for a row of KEEPS,
    which writes a file only for what it played. twice.txt in the run's folder keeps
    the second pass's output. A difference marks the run `suspect`, as in replay()."""
    there = pc.call("twice", name=run.name)[0]
    with open(run.folder / "twice.txt", "w", encoding="utf-8", newline="\n") as f:
        f.write(pc.scrub(there["log"]))
    found = there["record"]
    if found is None or found["exit"]:
        how = f"ended with exit {found['exit']}" if found else "left no result"
        return False, f"it {how}, so nothing was compared"
    text = f"{found['equal']} of {found['fields']} fields equal in {found['files']} files"
    if found["differ"]:
        text += f"; differs: {q.clean(', '.join(found['differ']))}"
        mark_suspect(pc, run)
    row = MODULES[ticket_row(run.ticket)]
    always = () if ticket_row(run.ticket) in KEEPS else row.get("replace", ())
    new = [rel for rel in run.packed["members"] if pc_remote.classify(rel, row["adopt"]) == "adopt"
           and pc_remote.classify(rel, always) != "adopt"]
    if found["files"] and not new:
        text += "; no new pair, so no battle was played twice"
    return bool(new) and not found["differ"] and not run.ticket.get("suspect"), text


def replay(pc, run):
    """What came out when the PC played battles of the run again (pc_remote.cross_check()): (True when all that could be
    compared are the same, False when not, None when there was nothing to compare, the counts as text). Nothing is played
    here; cross.txt in the run's folder keeps the output. A difference marks the run `suspect` on both machines, and a
    suspect run never passes again. What tools.history_replay cannot rebuild is counted and is no difference."""
    if not run.ticket.get("cross"):
        if MODULES.get(ticket_row(run.ticket), {}).get("logs") is False:
            return None, "none, the run logs no battles"
        return None, "none, the run is older than the PC's own replay"
    there = pc.call("cross", name=run.name)[0]
    cross = there["record"].get("cross")
    if cross is None:
        return False, f"none, {run.name} did not end with exit 0"
    with open(run.folder / "cross.txt", "w", encoding="utf-8", newline="\n") as f:
        f.write(pc.scrub(there["log"]))

    def counts(pattern):
        found = re.search(pattern, there["log"])
        return [int(n) for n in found.groups()] if found else None
    selected = counts(r"selected rows: (\d+) \(this pack (\d+), other pack (\d+)\)")
    rebuilt = counts(r"stored input hash: (\d+) of")
    errors = counts(r"error rows that replay to a result: (\d+) of .*same error (\d+), other error (\d+)")
    results = counts(r"stored outcome: (\d+) of \d+ \(differ (\d+), raise (\d+)\)") or [0, 0, 0]
    if cross["exit"] == 0 and not cross["battles"]:
        return None, "nothing could be compared: no battle was logged"
    if cross["exit"] not in (0, 1) or not (selected and rebuilt and errors):
        return False, f"the PC's cross-check did not run (exit {cross['exit']})"
    same, differ = results[0] + errors[1], results[1] + results[2] + errors[0] + errors[2]
    text = f"{same} of {selected[0]} battles same"
    if differ:
        text += f", {differ} differ"
        mark_suspect(pc, run)
    if selected[1] > rebuilt[0]:
        text += f", {selected[1] - rebuilt[0]} not rebuilt"
    if selected[2]:
        text += f", {selected[2]} of another pack than the run's"
    elif not same and not differ:
        text = f"nothing could be compared: {text}"
    return same > 0 and not differ and not selected[2] and not run.ticket.get("suspect"), text


def already_here(run, members):
    """The line that names the files of a suspect run that are in the work folders with the bytes the run gave them:
    of `members` ({path: [size, sha256]}), and of what `live` and earlier fetches placed (the run's live.json)."""
    told = {(rel, sha) for rel, (_, sha) in members.items()}
    file = run.folder / "live.json"
    if file.is_file():
        live = json.loads(file.read_text(encoding="utf-8"))
        told |= {pair for kind in ("files", "same", "fetched") for pair in live.get(kind, {}).items()}
    here = sorted({rel for rel, sha in told if pc_remote.safe(rel) and (run.base / rel).is_file()
                   and hashlib.sha256((run.base / rel).read_bytes()).hexdigest() == sha})
    with open(run.folder / "suspect.txt", "w", encoding="utf-8", newline="\n") as f:
        f.write("".join(f"{rel}\n" for rel in here))
    if not here:
        return "suspect: none of its files is here"
    more = f" and {len(here) - 5} more (pc-runs/{run.name}/suspect.txt)" if len(here) > 5 else ""
    return f"suspect: {len(here)} of its files are already here: {q.clean(', '.join(here[:5]))}{more}"


def same_unit(twins, mac_file, machine):
    """The run's file and this machine's file of one unit, without the fields that name the machine."""
    if len(twins) != 1:
        return False, f"{len(twins)} changed files have the name of the file here, not 1"
    try:
        documents = [json.loads(twins[0]), json.loads(mac_file.read_bytes())]
    except (OSError, ValueError):
        return False, "one of the two files is missing or is no JSON"
    fields, differ, ignored = pc_remote.unlike(documents, machine)
    text = f"{fields - len(differ)} of {fields} fields equal, {ignored} ignored"
    if differ:
        text += f"; differs: {q.clean(', '.join(differ[:3]))}"
    return not differ, text


def do_spool(pc, args, say):
    name = args.name
    if (Results(pc, name, "spool", "spool").ticket["canary"] or "").startswith("overlap="):
        raise PcError(f"{name} is an overlap canary: its battles are compared, never kept; nothing was merged", 4)
    if args.plan:
        run = Results(pc, name, "spool", "spool")
        files, size = pc.call("pack", timeout=CODE_TIMEOUT, name=run.name, what="spool", plan=True)[0]["spool"]
        say(f"spool {name}: {files} files, {size / 1e6:.1f} MB{minutes(size, 'down_mb_s')}; nothing fetched")
        return 0
    run = merge_spool(pc, name)
    say(run.ledger["line"])
    if "replayed" not in run.ledger:
        passed, text = replay(pc, run)
        suspect, unchecked = run.ticket.get("suspect"), 0 if passed else sum(owed(run).values())
        text = f"cross-check: {text}" + ("; the run is suspect" if suspect else "")
        if not suspect and run.ticket.get("cross") and (passed is False or unchecked):  # `resume` may bring another answer
            say(text + (f"; {unchecked} battles are merged here and not checked" if unchecked else ""))
            return 1
        run.note(replayed=[1 if suspect else 0, text], owed={})
    code, text = run.ledger["replayed"]
    say(text)
    if run.ticket.get("suspect"):
        try:
            members = pc.call("pack", timeout=CODE_TIMEOUT, name=name, what="results")[0]["members"]
        except PcError as e:
            if e.code not in (4, 5):  # dropped, or another run has to be fetched first
                raise
            members = {}
        here, placed = already_here(run, members), live_ledger(name)
        placed = (placed["files"] or placed["fetched"]) and "are already here" in here
        away = f"drop {name} --withdraw" if (run.folder / "fetched").exists() else f"fetch {name}"
        say(here + (f"; scripts/pc.py {away} moves away those that came with `live` or `fetch`" if placed else ""))
    return code


def next_name(pc, stem):
    names = [r["name"] for r in pc.call("runs")[0]["runs"]] + [p.name for p in paths.work_dir("pc-runs").glob(f"{stem}-*")]
    taken = [int(m[1]) for n in names if (m := re.fullmatch(rf"{stem}-(\d+)", n))]
    return f"{stem}-{max(taken, default=0) + 1}"


def mac_replay(digests):
    """What tools.replay_all printed on this machine in this state of the code, when it still played here (before
    ENV-12), else None. Nothing is started."""
    file = paths.work_dir("pc-runs") / "records" / f"{state_key(digests)}.mac.txt"
    return file.read_text(encoding="utf-8") if file.is_file() else None


TOTALS = (r"^(\d+) of (\d+) recorded battles reproduce exactly$",  # the last three lines of tools.replay_all
          r"^(\d+) of (\d+) recorded battles equal in every number \((\d+) numbers compared\)$",
          r"^played (\d+) of (\d+) enumerated battles; not played \d+(?: \(no pack: .*\))?$")


def exact(text):
    """An output of tools.replay_all: (its total as `N of M`, or None, why it proves nothing, "" when it does). It needs
    the three TOTALS, of the same number of battles, with numbers compared, and every other count full. A pack that no
    recorded battle needs says `0 of 0 ... (no battle)`; that is no gap."""
    found, why = [re.findall(p, text, re.M)[-1:] for p in TOTALS], []
    counts = [m for line in text.splitlines() if not line.endswith("(no battle)")
              for m in re.findall(r"\b(\d+) of (\d+) (?:recorded battles|enumerated battles|reproduce exactly)\b", line)]
    short = sum(n != of or int(of) == 0 for n, of in counts)
    if short:
        why.append(f"{short} counts are not full")
    if not all(found):
        why.append(f"{sum(map(len, found))} of 3 total lines: the output is cut")
    elif len({f[0][1] for f in found}) > 1:
        why.append("the totals are of different numbers of battles")
    elif int(found[1][0][2]) == 0:
        why.append("no number was compared")
    return " of ".join(found[0][0]) if found[0] else None, "; ".join(why)


def do_parity(pc, args, say):
    """R13: tools.replay_all on the PC, and a record when every recorded battle is exact there."""
    name = next_name(pc, "parity")
    do_start(pc, argparse.Namespace(
        name=name, tree=args.tree, command=["tools.replay_all"], after=args.after, canary=None, decided=None,
        decided_on=None, adopt=[], needs=[], workers=None, audit=False, unchecked=False, busy_ok=False), say)
    folder = paths.work_dir("pc-runs") / name
    digests = pc_remote.ticket_of(folder)["digests"]
    top = Path(git(args.tree, "rev-parse", "--show-toplevel", code=2))
    seen = until_over(pc, name, 5)
    do_fetch(pc, argparse.Namespace(name=name, tree=args.tree, partial=False), lambda line: None)
    if seen["exit"] != 0:
        raise PcError(f"{state_line(name, seen)}; no record; its log is pc-runs/{name}/log.txt", 1)
    if pc_remote.unequal(digests["mac"], mac_digests(top)):
        raise PcError("the tree on this machine changed during the run; no record", 6)
    there = (folder / "log.txt").read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    (total, why), kept = exact(there), mac_replay(digests["mac"])
    equal = [k for k in ("code", "engine", "pack") if k not in pc_remote.unequal(digests["mac"], digests["pc"])]
    a, b = (there if kept is None else kept).splitlines(), there.splitlines()
    differ = sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in
                 difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if tag != "equal")
    line = f"parity: digests {len(equal)} of 3 equal; {total or 'no count of'} recorded battles exact on the PC; " \
           "this machine played none"
    if len(equal) < 3 or why or differ:
        line += f"; {why}" if why else ""
        say(line + (f"; {differ} lines differ from the output kept here" if differ else "") + "; no record")
        if differ:
            say(f"the output of this machine is an earlier one, pc-runs/records/{state_key(digests['mac'])}.mac.txt: "
                "delete it if the recorded battles have changed since")
        return 1
    write_record("parity", digests["mac"], run=name, battles=total)
    say(line)
    return 0


def collected(tree):
    """How many tests pytest finds in `tree` on this machine."""
    done = subprocess.run([str(tree / ".venv" / "bin" / "python"), "-m", "pytest", "--collect-only", "-q",
                           "-p", "no:cacheprovider"], cwd=tree, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    found = re.search(r"^(\d+) tests? collected in ", done.stdout, re.M)
    if done.returncode or not found:
        raise PcError("the tests of the tree cannot be collected on this machine", 6, done.stdout + done.stderr)
    return int(found[1])


def do_gate(pc, args, say):
    top, commit = clean_tree(args.tree)
    script = Path(top) / "scripts" / "pr_gate.py"
    if not script.is_file() or f'"{ON_PC}"' not in script.read_text(encoding="utf-8"):
        raise PcError(f"scripts/pr_gate.py of this tree has no {ON_PC}, which the gate on the PC needs: bring the tree up to "
                      "date with main (R9)", 6)
    base = git(top, "rev-parse", "--verify", f"{args.base}^{{commit}}", code=2)
    name, scope = next_name(pc, "gate"), SCOPES[args.scope]
    active = room(pc, name, args.after, gate=True, beside=args.beside)
    facts = pc.call("info", tests=tests_root(pc.config))[0]
    quiet(facts, active, args.busy_ok)
    inputs = in_step(pc, scope, f" --scope {args.scope}")
    able(facts)
    if args.recorded:
        refuse_unrecorded(no_record(pc, args, inputs))  # before the code is sent
    digests, tests = mac_digests(top), collected(top)
    if send_code(pc, top, args.base) != commit:
        raise PcError("the tree's HEAD changed during the checks (R8)", 6)
    trees = [git(top, "rev-parse", "--verify", f"{c}^{{tree}}") for c in (commit, base)]
    reason = no_record(pc, args, inputs)
    if args.recorded:
        refuse_unrecorded(reason)
    ticket = {"name": name, "kind": "gate", "module": "scripts/pr_gate.py", "arguments": [*GATE_ARGUMENTS],
              "key": gate_key(*trees, inputs.files, GATE_ARGUMENTS, scope), "trees": trees, "unrecorded": reason,
              "commit": commit, "base": base, "collected": tests, "beside": [] if args.beside else None,
              "digests": {"mac": digests}, "inputs": inputs.total, "patterns": scope, "workers": None,
              "decided": None, "decided_on": None, "adopt": [], "audit": False, "unchecked": False, "canary": None,
              "pack": None, "after": args.after, "uv": pc.config["uv"]}
    prepare(pc, ticket, inputs)
    for other in ticket["beside"]:
        file = paths.work_dir("pc-runs") / other / "ticket.json"
        if file.is_file():
            pc_remote.write_json(file, {**pc_remote.ticket_of(file.parent), "beside": [name]})
    begin(pc, name, 1, say)
    if reason:
        say(f"no record will be kept: {reason}")
    seen = until_over(pc, name, GATE_EVERY)
    if seen["state"] != "ended":  # it may be resumed
        say(f"{state_line(name, seen)}; no verdict")
        return LOOK_CODE[seen["state"]]
    return do_fetch(pc, argparse.Namespace(name=name, tree=args.tree, partial=False), say)


def test_id(case):
    """The pytest id of a `testcase` of a junit.xml: its classname is the file and the classes, joined by dots."""
    parts, name = case.get("classname", "").split("."), case.get("name", "")
    if parts == [""]:  # a file that was skipped as a whole
        return name.replace(".", "/") + ".py"
    file = next((i for i, part in enumerate(parts) if part.startswith("test_")), len(parts) - 1) + 1
    return "::".join(["/".join(parts[:file]) + ".py", *parts[file:], name])


def verdict(run, seen, tree):
    """What a fetched gate says: (its lines, the last one counts the lines and the tests, the exit code, and the facts
    for the record of a gate that passed)."""
    if seen["state"] != "ended":
        return [f"{state_line(run.name, seen)}; no verdict"], LOOK_CODE[seen["state"]], {}
    file = run.folder / "log.txt"
    log = file.read_text(encoding="utf-8", errors="replace") if file.is_file() else ""
    summary = [line for line in log.splitlines() if re.match(r"[^:]+: (PASS|FAIL|SKIPPED)\b", line)]
    good = sum(re.match(r"[^:]+: PASS\b", line) is not None for line in summary)
    lines, count = list(summary), f"gate: {good} of {len(summary)} lines PASS on the PC; tests "
    code = 0 if seen["exit"] == 0 and good and not any(re.match(r"[^:]+: FAIL\b", line) for line in summary) else 1
    try:
        cases = list(ElementTree.parse(run.folder / "junit.xml").getroot().iter("testcase"))
    except (OSError, ElementTree.ParseError):
        return [*lines, count + "not counted: junit.xml is missing or cannot be read"], 1, {}
    failed = sum(c.find("failure") is not None or c.find("error") is not None for c in cases)
    skipped = [test_id(c) for c in cases if (s := c.find("skipped")) is not None and s.get("type") != "pytest.xfail"]
    passed, known = len(cases) - failed - len(skipped), run.ticket["collected"]
    left = ", ".join(MAC_LINES)
    if skipped:
        file = run.folder / "skipped.txt"
        with open(file, "w", encoding="utf-8", newline="\n") as f:
            f.write("".join(f"{i}\n" for i in skipped))
        there = shlex.quote("@" + os.path.relpath(file, os.path.realpath(tree)))
        lines.append(f"left for the Mac: {len(skipped)} skipped tests: .venv/bin/python -m pytest -q {there}")
        lines.append(f"left for the Mac: {left}")
    else:
        lines.append(f"nothing left for the Mac but {left}")
    count += f"{passed} passed, {len(skipped)} skipped{f', {failed} failed' if failed else ''} of {known} collected"
    if len(cases) != known:
        count += "; the tests were not collected the same on both"
    facts = {"passed": passed, "skipped": skipped, "lines": summary}
    return [*lines, count], code if passed + len(skipped) == known else 1, facts


def withdraw(run):
    """Move what `live` placed, and for a suspect run what `fetch` placed too, to `withdrawn/`, unless somebody has
    written it since: (how many files are in `withdrawn/`, the names of the others, how many files that lay there when the
    run began are back in their place)."""
    back, placed = 0, [run.ledger["files"], run.ledger["fetched"] if run.ticket.get("suspect") else {}]
    with run.placing():
        for rel in sorted({rel for noted in placed for rel in noted}):
            shas, to = [noted[rel] for noted in placed if rel in noted], run.folder / "withdrawn" / rel
            if any(run.take_aside(rel, sha) for sha in shas):
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(run.aside(run.base / rel), to)
            elif not to.is_file() or file_sha(to) not in shas:  # else a drop that was killed had moved it
                continue
            back += run.put_first_back(rel)
            for noted in placed:
                noted.pop(rel, None)
    run.note()
    return sum(p.is_file() for p in (run.folder / "withdrawn").rglob("*")), sorted({*placed[0], *placed[1]}), back


def withdrawn(run):
    """withdraw(), as the end of a line."""
    moved, left, back = withdraw(run)
    names = f": {q.clean(', '.join(left[:5]))}" if run.ticket.get("suspect") else ""
    return f"; {moved} live files moved to pc-runs/{run.name}/withdrawn" \
           + (f", {back} files from before the run put back" if back else "") \
           + (f", {len(left)} left: changed or gone since{names}" if left else "")


def do_drop(pc, args, say):
    mine = paths.work_dir("pc-runs") / args.name
    closed = (mine / "fetched").exists()
    if not (mine / "ticket.json").is_file() or closed and not args.withdraw:
        return drop(pc, args, say)
    with live_lock(mine):  # before the ledger is read: a first `live` round may be under way
        run = Results(pc, args.name, "results", "live")
        live_settle(run)
        placed = run.ledger["files"]
        if placed and not closed and not (args.keep or args.withdraw):
            raise PcError(f"{len(placed)} files of {args.name} came here with live fetches: --keep leaves them, "
                          "--withdraw moves them away; nothing was dropped", 2)
        moves = placed or run.ticket.get("suspect") and run.ledger["fetched"]
        return drop(pc, args, say, run if moves and args.withdraw else None)


def drop(pc, args, say, live=None):
    """`live`: the run whose live results are withdrawn when the PC has dropped it, or when it is suspect."""
    gone = pc.call("drop", timeout=CODE_TIMEOUT, name=args.name)[0]
    word = gone["fetched"]
    mine, back = paths.work_dir("pc-runs") / args.name, ""
    if live and (word == "dropped" or live.ticket.get("suspect")):
        back = withdrawn(live)
    elif live:
        back = "; nothing withdrawn: its results are fetched"
    if mine.is_dir() and not (mine / "fetched").exists() and word == "dropped":
        (mine / "fetched").write_text("dropped\n", encoding="utf-8")
    moved = f"; {gone['moved']} files moved to trash/{gone['n']}" if gone.get("moved") else ""
    kept = f"; {gone['kept']} kept: changed since" if gone.get("kept") else ""
    say(f"{args.name}: {word}{moved}{kept}{back}")


@contextlib.contextmanager
def snapshot(top):
    """(store, commit, changed, new): the tree at `top` as it is now, as a commit on its HEAD, the files that differ from
    HEAD and those of them that HEAD has not; HEAD itself when none does. Works on a copy of the index, and what git
    writes goes to `store`, a temporary repository that reads this one's objects: nothing here changes."""
    head = git(top, "rev-parse", "HEAD", code=2)
    with tempfile.TemporaryDirectory() as tmp:
        store, index = Path(tmp) / "store", Path(tmp) / "index"
        git(tmp, "init", "-q", "--bare", "--template=", str(store))
        objects = Path(top, git(top, "rev-parse", "--git-path", "objects")).resolve()
        (store / "objects" / "info").mkdir(exist_ok=True)
        (store / "objects" / "info" / "alternates").write_text(f"{objects}\n", encoding="utf-8")
        real = Path(git(top, "rev-parse", "--absolute-git-dir")) / "index"
        if real.is_file():
            shutil.copy2(real, index)  # with its time: git reads a file changed at that time again
        env = {"GIT_INDEX_FILE": str(index), "GIT_OBJECT_DIRECTORY": str(store / "objects")}
        git(top, "add", "-A", env=env)
        tree = git(top, "write-tree", env=env)
        words = git(store, "diff-tree", "-r", "-z", "--name-status", "--no-renames", head, tree).split("\0")[:-1]
        changed, new = words[1::2], [name for kind, name in zip(words[::2], words[1::2]) if kind == "A"]
        commit = git(store, "commit-tree", tree, "-p", head, "-m", "snapshot", env=SNAPSHOT_BY) if changed else head
        yield store, commit, changed, new


def token_search():
    """A function: some bytes -> whether they hold a login token of the captures here."""
    found = pc_remote.scope_files(mac_base(), GATE_INPUTS)[0]
    return clean_streams.holder(clean_streams.emptied(found, stream_key()))


def refuse_tokens(store, commit, known, search):
    """Every file that a commit which the PC has not brings along, also one that a later commit changes or removes."""
    lines = git(store, "rev-list", "--objects", commit, *(f"^{k}" for k in known)).splitlines()
    out = io.BytesIO(subprocess.run(["git", "-C", str(store), "cat-file", "--batch"], capture_output=True, check=True,
                                    input="".join(f"{line.split(' ')[0]}\n" for line in lines).encode()).stdout)
    holds, tokens = search(), []
    for line in lines:
        _, kind, size = out.readline().split()
        data = out.read(int(size))
        out.read(1)
        if kind == b"blob" and holds(data):
            tokens.append(line.partition(" ")[2])
    if tokens:
        raise PcError(f"{len(tokens)} files of commits that the PC has not hold a login token of a capture: "
                      f"{', '.join(map(q.clean, tokens[:NAMED]))}; nothing was sent (R15)", 4, "\n".join(tokens))


def refuse_unfit(store, commit, changed, new, search):
    """Nothing leaves this machine that a commit could not hold, or that somebody may not have meant to send."""
    refuse_keys(store, [commit])
    away = [f for f in new if "/" not in f or f.split("/")[0] not in TEST_FOLDERS]
    if away:
        folders = ", ".join(f"{f}/" for f in TEST_FOLDERS)
        raise PcError(f"{len(away)} files that are not committed lie outside {folders}: "
                      f"{', '.join(map(q.clean, away[:NAMED]))}; nothing was sent: move them away, or commit what "
                      "belongs to the code", 4, "\n".join(away))
    p = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "check_no_game_data.py"), "--commits", "--no-walk",
                        commit], cwd=store, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    if p.returncode:
        first = next((line for line in p.stdout.splitlines() if line), f"exit {p.returncode}")
        raise PcError(f"the data check refuses the tree: {q.clean(first)}; nothing was sent", 4, p.stdout + p.stderr)
    key, streams, tokens = stream_key(), [], []
    holds = search() if changed else None
    for name in changed:
        p = subprocess.run(["git", "-C", str(store), "cat-file", "blob", f"{commit}:{name}"], capture_output=True)
        if p.returncode:  # a deleted file has no blob
            continue
        if clean_streams.side(name) or clean_streams.disguised(p.stdout, key):
            streams.append(name)
        if holds(p.stdout):
            tokens.append(name)
    if tokens:
        raise PcError(f"{len(tokens)} files hold a login token of a capture: {', '.join(map(q.clean, tokens[:NAMED]))}; "
                      "nothing was sent (R15)", 4, "\n".join(tokens))
    if streams:
        raise PcError(f"{len(streams)} files look like a capture, which may hold a login token: "
                      f"{', '.join(map(q.clean, streams[:NAMED]))}; nothing was sent (R15)", 4, "\n".join(streams))


def send_snapshot(far, store, commit, search):
    """Make sure that the tests root has `commit` of the repository `store`. Like send_code(), for a snapshot()."""
    answer = far.call("t_have", commits=[commit], run_root=far.run_root)[0]
    if not answer["missing"]:
        return
    kinds = git(store, "cat-file", "--batch-check", stdin="".join(t + "\n" for t in answer["tips"]))
    known = sorted({line.split()[0] for line in kinds.splitlines() if line.split()[1] == "commit"})
    refuse_keys(store, [commit], known)
    refuse_tokens(store, commit, known, search)
    without = [f"^{k}" for k in known]
    ref, bundle = "refs/pc-test/snapshot", store / "bundle"  # a bundle carries refs, not bare commits
    git(store, "update-ref", ref, commit)
    git(store, "bundle", "create", "-q", str(bundle), ref, *without)
    size = bundle.stat().st_size
    if size > TEST_BUNDLE:
        objects = git(store, "rev-list", "--objects", commit, *without)
        rows = git(store, "cat-file", "--batch-check=%(objecttype) %(objectsize) /%(rest)", stdin=objects + "\n")
        blobs = sorted(((int(n), name[1:]) for kind, n, name in (r.split(" ", 2) for r in rows.splitlines())
                        if kind == "blob"), reverse=True)
        most = ", ".join(f"{q.clean(name)} ({n / 1e6:.1f} MB)" for n, name in blobs[:3])
        raise PcError(f"the snapshot is {size / 1e6:.1f} MB, over the limit of {TEST_BUNDLE / 1e6:g} MB; nothing was "
                      f"sent; the largest files: {most}", 4)
    far.call("t_receive", bundle.read_bytes(), timeout=CODE_TIMEOUT, refs=[ref], commits=[commit], run_root=far.run_root)


def selected(top, args):
    """The arguments of pytest_parts.py that choose the tests."""
    if not (args.what or args.k):
        raise PcError("name a test file, an id or -k EXPR; the whole suite is scripts/gate.py", 2)
    for text in args.what:
        file = text.partition("::")[0]
        path = top / file
        if not file or file.startswith(("/", "-", "@")) or ".." in file.split("/") or not path.exists() \
                or not path.resolve().is_relative_to(top.resolve()):
            raise PcError(f"not a test path or id below the top of the tree: {q.clean(text)}", 2)
    given = {"-k": args.k, "-m": args.m}
    return [*(word for option, text in given.items() if text for word in (option, text)), *args.what]


def test_key(top):
    return hashlib.sha256(str(Path(top).resolve()).encode()).hexdigest()[:12]


def skipped_ids(top):
    """The file with the ids, one a line, of the tests that the last `test` of the tree at `top` skipped on the PC; it is
    not there when none was. scripts/pr_gate.py --changed runs them on this machine."""
    return paths.work_dir("logs") / f"pc-test-{test_key(top)}-skipped-ids.txt"


def do_test(pc, args, say):
    top = Path(git(args.tree, "rev-parse", "--show-toplevel", code=2))
    select = selected(top, args)
    if not (top / "scripts" / "pytest_parts.py").is_file():
        raise PcError("this tree has no scripts/pytest_parts.py: bring it up to date with main", 6)
    far = type(pc)({**pc.config, "wsl_root": tests_root(pc.config)})
    far.run_root = pc.root
    with snapshot(top) as (store, commit, changed, new):
        search = functools.cache(token_search)  # it reads every capture: once a call, and not when nothing goes
        refuse_unfit(store, commit, changed, new, search)
        if new:
            more = f" and {len(new) - NAMED} more; log: {write_log(pc.scrub, ''.join(f'{n}{chr(10)}' for n in new))}"
            say(f"files that are not committed and go along: {', '.join(map(q.clean, new[:NAMED]))}"
                f"{more if len(new) > NAMED else ''}")
        send_snapshot(far, store, commit, search)
    key, ids = test_key(top), skipped_ids(top)
    ids.unlink(missing_ok=True)  # before the call: a call that fails must not leave the ids of an older one
    data, download = far.call("t_run", timeout=CODE_TIMEOUT + 2 * args.wait + args.max + CALL_TIMEOUT, key=key,
                              commit=commit, run_root=pc.root, uv=pc.config["uv"], jobs=args.jobs, max=args.max,
                              wait=args.wait, select=select, options=["-x"] if args.x else [])
    if data["removed"]:
        names = ", ".join(f"{name} ({size / 1e6:.0f} MB)" for name, size in data["removed"])
        say(f"test trees on the PC not used for 7 days, removed: {names}")
    found = json.loads(gzip.decompress(download))
    logs = paths.work_dir("logs")
    logs.mkdir(parents=True, exist_ok=True)
    skips = logs / f"pc-test-{key}-skipped.txt"
    skips.unlink(missing_ok=True)

    def keep(path, text):
        with open(path, "w", encoding="utf-8", errors="backslashreplace", newline="\n") as f:
            f.write(pc.scrub(text))
    keep(logs / f"pc-test-{key}.log", found["log"])

    compiled = re.findall(r"^compileall[^:\n]*: (?:PASS|FAIL|SKIPPED).*$", found["log"], re.M)
    for line in compiled:
        if ": PASS" not in line:
            say(q.clean(line))
    if len(compiled) < 2 and data["codes"][0] is not None:
        say("compileall: FAIL, the functions of scripts/pr_gate.py could not be used; see the log")
    count, end = None, f"snapshot of {len(changed)} changed files; not a gate"
    for count in TEST_COUNT.finditer(found["log"]):  # the last one: a failed test may have printed such a line too
        pass
    log = f"log: logs/pc-test-{key}.log in the work folder"
    if data["codes"][-1] is None:
        done = re.findall(r"^now: (pytest .*)$", found["log"], re.M)
        say(f"{q.clean(done[-1])}; {log}" if done else log)
        say(f"tests on the PC: ended at the time limit of {args.max} s, no count; {end}")
        return 1
    if count is None:
        why = re.findall(r"^tests: (.*)$", found["log"], re.M)
        say(log)
        say(f"tests on the PC: nothing ran: {q.clean(why[-1]) if why else 'pytest_parts.py gave no count'}; {end}")
        return 1
    passed, skipped, failed, total, jobs = map(int, count.groups())
    cases = list(ElementTree.fromstring(found["junit"]).iter("testcase")) if found["junit"] else []
    bad = [test_id(c) for c in cases if c.find("failure") is not None or c.find("error") is not None]
    for name in bad[:20]:
        say(f"failed: {q.clean(name)}")
    if len(bad) > 20:
        say(f"failed: {len(bad) - 20} more; {log}")
    elif failed or data["codes"] != [0, 0]:
        say(log)
    if passed + skipped + failed != total or (data["codes"][1] and not failed):  # a test or a part did not report
        say(q.clean(count[0]))
    if skipped:
        left = [(test_id(c), s) for c in cases if (s := c.find("skipped")) is not None and s.get("type") != "pytest.xfail"]
        keep(skips, "".join(f"{name}: {' '.join((s.get('message') or '').split())}\n" for name, s in left))
        keep(ids, "".join(f"{name}\n" for name, _ in left))
        say(f"skipped {skipped}: they need this machine's files or macOS; scripts/gate.py runs them "
            f"(logs/{skips.name} in the work folder)")
    say(f"tests on the PC: {'' if passed or failed else 'nothing ran: '}{passed} passed, {skipped} skipped, "
        f"{failed} failed of {total} in {data['seconds']:.0f} s; {jobs} at a time; {end}")
    return 0 if data["codes"] == [0, 0] and passed and not failed else 1


def describe(ticket):
    said = f"; decided {ticket['decided_on']}: {' '.join(ticket['decided'].split())[:60]}" if ticket["decided"] else ""
    return f"{ticket['name']}: {ticket['kind']}{', unchecked' if ticket['unchecked'] else ''}" \
           f"{', suspect' if ticket.get('suspect') else ''}" \
           f"{', beside ' + ' '.join(ticket['beside']) if ticket.get('beside') else ''}{said}"


def write_log(scrub, text):
    """Keep the detail of one call; returns the log's name, for the printed line."""
    logs = paths.work_dir("logs")
    logs.mkdir(parents=True, exist_ok=True)
    path, log = q.new_log(logs, "pc")
    with log:
        log.write(scrub(text).encode("utf-8", "backslashreplace"))
    return f"logs/{path.name} in the work folder"


def scope_pattern(text):
    if not pc_remote.safe(text) or "**" in text:
        raise argparse.ArgumentTypeError("a path below afk-work/ or afk-work-hotupdate/, without `..` or `**`")
    return text


def far_folder(text):
    if not text.startswith("/") or not VALUE.fullmatch(text):
        raise argparse.ArgumentTypeError("an absolute path on the PC of A-Z, a-z, 0-9 and _.@/~-")
    return text


def whole_number(text):
    if not text.isdecimal() or int(text) == 0:
        raise argparse.ArgumentTypeError("a whole number above 0")
    return int(text)


def number_or_0(text):
    return 0 if text == "0" else whole_number(text)


def main(argv, transport=None, out=None):
    """`transport`: by default what the config says, Here or Ssh."""
    out = out or sys.stdout
    argv, command = argv[1:], None
    if argv[:1] == ["start"] and "--" in argv:  # what follows is the run's, whatever it looks like
        argv, command = argv[:argv.index("--")], argv[argv.index("--") + 1:]
    parser = argparse.ArgumentParser(prog="pc.py", description="Drive the run-only PC.")
    verbs = parser.add_subparsers(dest="verb", required=True)
    verbs.add_parser("init", help="make the run folders on the PC").set_defaults(do=do_init)
    check = verbs.add_parser("check", help="is the PC there, and what is free")
    check.add_argument("--link", action="store_true", help="time 4 MB each way")
    check.set_defaults(do=do_check)
    threads = verbs.add_parser("threads", help="hold everything of ours to N processors of the PC, live runs too")
    threads.add_argument("n", nargs="?", metavar="N", type=number_or_0, help="0 lifts the cap; none: print it")
    threads.set_defaults(do=do_threads)
    code = verbs.add_parser("code", help="bring the PC the commit of a clean tree")
    code.add_argument("--tree", default=ROOT, help="the tree on this machine (default: the one of this script)")
    code.set_defaults(do=do_code)
    inputs = verbs.add_parser("inputs", help="compare the files a run reads; --push sends what differs")
    inputs.add_argument("--scope", choices=SCOPES, default="sim")
    inputs.add_argument("--needs", metavar="PATTERN", type=scope_pattern, action="append", default=[],
                        help="one more path of the work folders, for this call")
    inputs.add_argument("--push", action="store_true", help="send what is missing there or differs")
    inputs.add_argument("--limit", metavar="MB", type=whole_number, help=f"the most --push may send ({LIMIT_MB})")
    inputs.add_argument("--prune", action="store_true", help="move what only the PC has to its trash folder")
    inputs.add_argument("--rehash", action="store_true", help="read every file again on both sides")
    inputs.set_defaults(do=do_inputs)
    sweep = verbs.add_parser("sweep", help="look for login tokens in what travels, and for full captures on the PC")
    sweep.add_argument("--scope", choices=SCOPES, default="gate")
    sweep.add_argument("--local", action="store_true", help="only what travels, without asking the PC")
    sweep.add_argument("--root", metavar="PATH", type=far_folder, nargs="+", action="extend", default=[],
                       help="one more folder of the PC beside the run root")
    sweep.set_defaults(do=do_sweep)
    start = verbs.add_parser("start", help="check the rules, then start a named run: start NAME ... -- MODULE [ARG...]")
    start.add_argument("name")
    start.add_argument("--tree", default=ROOT, help="the tree on this machine that the results are for")
    start.add_argument("--decided", metavar="TEXT", help="the maintainer's words that name this search")
    start.add_argument("--decided-on", metavar="YYYY-MM-DD")
    start.add_argument("--after", metavar="RUN", help="begin when RUN, the last of the chain, is over")
    start.add_argument("--workers", type=whole_number, metavar="N", help="GAMELAB_WORKERS for the run")
    start.add_argument("--canary", metavar="spool|twice|overlap=FILE", help="the run is the first unit, to compare")
    start.add_argument("--unchecked", action="store_true", help="a batch without a canary record")
    start.add_argument("--adopt", metavar="GLOB", action="append", default=[], help="one more place for results")
    start.add_argument("--needs", metavar="PATTERN", type=scope_pattern, action="append", default=[],
                       help="one more path of the work folders that the run reads")
    start.add_argument("--audit", action="store_true", help="note every file of the work folders that the run reads")
    start.add_argument("--busy-ok", action="store_true", help="start although something else loads the PC")
    start.add_argument("--dry", action="store_true", help="make every check of a start and begin nothing")
    start.set_defaults(do=do_start)
    for verb, do, text in (("look", do_look, "the state of a run and the end of its log"),
                           ("wait", do_wait, "look when the run is over"),
                           ("stop", do_stop, "end a run with everything it started"),
                           ("resume", do_resume, "one more attempt of a run that did not end well")):
        p = verbs.add_parser(verb, help=text)
        p.add_argument("name")
        p.set_defaults(do=do)
        if verb == "wait":
            p.add_argument("--every", type=float, default=30, metavar="S")
            p.add_argument("--max", type=float, metavar="S", help="give up waiting after S seconds (exit 10)")
    live = verbs.add_parser("live", help="place the finished results of a run that is still going, round by round")
    live.add_argument("name")
    live.add_argument("--every", type=float, default=LIVE_EVERY, metavar="S", help=f"between two rounds ({LIVE_EVERY})")
    live.add_argument("--once", action="store_true", help="what is ready now, without waiting for the end")
    live.add_argument("--max", type=float, metavar="S", help="give up after S seconds (exit 10)")
    live.add_argument("--tree", default=ROOT, help="the tree on this machine that the results are for")
    live.set_defaults(do=do_live)
    fetch = verbs.add_parser("fetch", help="bring back what a run wrote")
    fetch.add_argument("name")
    fetch.add_argument("--tree", default=ROOT, help="the tree on this machine that the results are for")
    fetch.add_argument("--partial", action="store_true", help="what a run finished that did not end with exit 0")
    fetch.set_defaults(do=do_fetch)
    spool = verbs.add_parser("spool", help="bring back a run's battles into the history store")
    spool.add_argument("name")
    spool.add_argument("--plan", action="store_true", help="say how much it is and fetch nothing")
    spool.set_defaults(do=do_spool)
    parity = verbs.add_parser("parity", help="replay the recorded battles on the PC and count the exact ones")
    parity.add_argument("--tree", default=ROOT, help="the tree on this machine that the record is for")
    parity.add_argument("--after", metavar="RUN", help="begin when RUN, the last of the chain, is over")
    parity.set_defaults(do=do_parity)
    gate = verbs.add_parser("gate", help="run scripts/pr_gate.py on the PC and count what it shows")
    gate.add_argument("--tree", default=ROOT, help="the tree on this machine whose HEAD is checked")
    gate.add_argument("--base", metavar="REF", default="origin/main", help="the branch for the battle count before")
    gate.add_argument("--after", metavar="RUN", help="begin when RUN, the last of the chain, is over")
    gate.add_argument("--beside", action="store_true", help="begin although a search is live")
    gate.add_argument("--busy-ok", action="store_true", help="start although something else loads the PC")
    gate.add_argument("--recorded", action="store_true", help="refuse to begin when a pass could not be recorded")
    gate.add_argument("--scope", choices=SCOPES, default="gate", help="the inputs that must be in step")
    gate.set_defaults(do=do_gate)
    test = verbs.add_parser("test", help="run chosen tests of this tree on the PC, changes included; no gate")
    test.add_argument("what", nargs="*", metavar="PATH|ID", help="a test file or id, from the top of the tree")
    test.add_argument("-k", metavar="EXPR", help="as pytest's")
    test.add_argument("-m", metavar="EXPR", help="as pytest's")
    test.add_argument("-x", action="store_true", help="each part of the tests stops at its first failure")
    test.add_argument("--tree", default=".", help="the tree on this machine (default: the one of the current folder)")
    test.add_argument("--jobs", type=whole_number, metavar="N",
                      help="test processes at a time (half of what `threads` allows; at most all of it)")
    test.add_argument("--max", type=whole_number, default=TEST_MAX, metavar="S",
                      help=f"end the tests after S seconds ({TEST_MAX})")
    test.add_argument("--wait", type=whole_number, default=TEST_WAIT, metavar="S",
                      help=f"for another call of this tree, and for room, at most S seconds each ({TEST_WAIT})")
    test.set_defaults(do=do_test)
    drop = verbs.add_parser("drop", help="be done with a run without its results")
    drop.add_argument("name")
    after = drop.add_mutually_exclusive_group()
    after.add_argument("--keep", action="store_true", help="leave the files that `live` placed here")
    after.add_argument("--withdraw", action="store_true", help="move the files that `live` placed here away")
    drop.set_defaults(do=do_drop)
    runs = verbs.add_parser("runs", help="every run and its state")
    runs.add_argument("--local", action="store_true", help="the runs not fetched yet, without asking the PC")
    runs.set_defaults(do=do_runs)
    args = parser.parse_args(argv)
    if args.verb == "start":
        args.command = command
        if not command:
            start.error("start NAME [options] -- MODULE [ARG...]")
    if args.verb == "inputs":
        if args.limit is not None and not args.push:
            inputs.error("--limit goes with --push")
        args.limit = args.limit or LIMIT_MB

    scrub = str
    try:
        config = load_config(stop=True) if args.verb == "stop" else load_config()
        pc = (transport or (Here if "here" in config else Ssh))(config)
        scrub = pc.scrub
        return args.do(pc, args, lambda line: print(scrub(line), file=out, flush=True)) or 0
    except paths.InsideRepoError as e:
        print(scrub(str(e)), file=out)
        return 2
    except PcError as e:
        where = "; log: " + write_log(scrub, f"{e}\n{e.detail}\n") if e.detail else ""
        print(scrub(f"{args.verb}: {e}{where}"), file=out)
        return e.code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
