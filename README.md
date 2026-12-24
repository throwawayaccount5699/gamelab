# gamelab

A study of one Unity IL2CPP + Lua game from your own copy of it: a catalog of its client-server messages, a local
offline server that speaks its protocol, and a battle simulator that runs the game's own battle code.

**No game files are in this repository**: only code, documentation in our own words and made-up test data
([docs/data-policy.md](docs/data-policy.md)). It is published for reference. It takes no issues and no outside
contributions, and comes with no support; fork it freely ([LICENSE](LICENSE)).

## What was reached

Each number is a total that the command beside it prints; the simulator's is over the captures of this project, and
yours will differ.

| Part | Total | Command | Needs |
|---|---|---|---|
| [Protocol catalog](docs/protocol/README.md) | 3,034 rows: 1,446 client to server, 1,441 server to client, 147 pushes | `python -m tools.catalog_doc` | nothing |
| Message schemas, written out as `.proto` files | 214 in the iOS 1.8.21 build | `python -m tools.find_descriptors ../afk-work/igame/Pb/igame.pbe` | the decoded script pack |
| [Battle simulator](docs/sim/rules.md) | 152 of 152 recorded battles reproduce exactly | `python -m tools.replay_all` | the decoded script packs, your own captures |
| Tests | those that need game files skip without them | `python -m pytest -q` | nothing |
| No game data in here | 0 findings (it prints nothing and exits 0) | `python -I scripts/check_no_game_data.py` | nothing |

The simulator hosts the game's own battle scripts instead of porting them, so it needs your copy to run. A check of
every commit, not a promise, keeps game data out.

## What you need

- For the lines marked `# no game files needed`: [`uv`](https://docs.astral.sh/uv/), which also installs a new enough
  Python (3.11+) if the computer has none.
- For most of the rest: your own copy of the game, and three keys from it, as the files `asset.key` (script pack and
  configs), `request.key` (requests) and `sign.key` (signatures) in `afk-work/keys/`. This repository does not contain
  the keys and has no tool to extract them. Without them most commands stop.
- For anything about your account: your own captures of your own traffic.

Some tools can send requests to the game's official servers, for example `tools.fetch_records`. Use them only as your
own account, the account of the person who runs the tool. The offline server listens on your own machine by default
and never passes anything on to the official servers.

## Quick start

```sh
uv sync                              # builds .venv/ from uv.lock
.venv/bin/python -m pytest -q        # the tests; takes minutes

# no game files needed
.venv/bin/python -m tools.catalog_doc              # the catalog's totals
.venv/bin/python -m tools.battle_catalog check     # the battle modes and how each is known
.venv/bin/python scripts/cmds.py battle            # find a command by a word
.venv/bin/python -m tools.simulate tests/fixtures/battle_example.json    # a toy loop with made-up rules, not the game's engine
```

Put the game beside the repository, whose own folder name is free. No settings are needed:

```
projects/
├── gamelab/         this repository (code and docs only)
├── afk-game/        your .apk, .ipa and Windows install folder (read-only)
└── afk-work/        everything the tools write (created on first run)
```

The first two need a build in `afk-game/`; the second reads an `.ipa` and also needs the asset key; the third reads what
the second wrote:

```sh
.venv/bin/python -m tools.inventory                                         # what is in each build
.venv/bin/python -m tools.decode_pkg                                        # script pack -> afk-work/igame/
.venv/bin/python -m tools.find_descriptors ../afk-work/igame/Pb/igame.pbe   # schemas -> afk-work/protos/
```

To keep the folders somewhere else on one machine, set `GAMELAB_GAME_DIR` and `GAMELAB_WORK_DIR` in your shell
profile. They are never committed.

## What this repository is not

- Not a place to ask or report: issues are off, and there is no support.
- Not open to outside contributions: pull requests from outside are closed. Fork it and change what you like.
- Not a download of the game, its data or its keys, and not a hosted service.

## Further reading

- [docs/README.md](docs/README.md): index of every note
- [AGENTS.md](AGENTS.md): read this first if you use a coding agent
- [CONTRIBUTING.md](CONTRIBUTING.md): the rules the collaborators work by
