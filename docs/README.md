# Documentation

These notes record what has been measured in your own copy of the game. Headline counts are
the numbers measured when the note was written; the linked page gives the method and the caveats. No game data is
included. When you add a note, add a row here. A note that is not listed here does not exist for other agents.

Pull request and issue numbers and commit ids in text written before this repository do not refer to it. `NOTES/` in a path is the maintainer's private notes (measurements, fixes, leads, plans); it
is not needed to build, test or use anything here. `PROTO-n`, `SRV-n`, `SIM-n`, `OPT-n`, `WEB-n`, `ENV-n` and `LD-n` are
labels of a private work list: read them as opaque names.

## Start here

| Document | What it covers |
|---|---|
| [design.md](design.md) | Builds and where things are in each, order of work, architecture, open blockers. |
| [data-policy.md](data-policy.md) | Rule #1: what may and may not be in the repository, personal information included, and how it is enforced. |
| [agent_collaboration.md](agent_collaboration.md) | How agents share results: message blocks, evidence tags, what an agent may do unattended. |
| [emulator.md](emulator.md) | Live testing on the Android emulator (LDPlayer): setup, offline and own-session rules. |
| [accounts.md](accounts.md) | ENV-2: the game account as an explicit choice: the registry in `WORK/keys`, `--acct`, `tools.accounts` and the contract per tool. |
| [agents/issue-tracker.md](agents/issue-tracker.md) | For the engineering skills: where issues live, how to read them, and the draft file an agent writes instead of posting. |
| [agents/triage-labels.md](agents/triage-labels.md) | For the engineering skills: the five triage labels. |
| [agents/domain.md](agents/domain.md) | For the engineering skills: where the glossary and the decision records live, and how to use them. |
| [agents/models.md](agents/models.md) | Which model does which work, and what an agent of another provider may do. |

## Protocol (PROTO)

| Document | What it covers |
|---|---|
| [protocol/README.md](protocol/README.md) | Method, schema sources, message status levels, what may be written. |
| [protocol/transport.md](protocol/transport.md) | Transport, frame header spec, connection sequence. |
| [protocol/messages.md](protocol/messages.md) | The catalog, one row per message. |
| [protocol/battles.md](protocol/battles.md) | One row per battle mode: its start request, where its `BtData` arrives, the config tables of its groups, and how each link is known (PROTO-11). |

## Server (SRV)

| Document | What it covers |
|---|---|
| [server/README.md](server/README.md) | Running the offline server, pointing the client at it, handler status, writing a handler. |

## Simulator (SIM)

| Document | What it covers |
|---|---|
| [sim/rules.md](sim/rules.md) | Battle rules contract: each formula and how it was confirmed; each recorded battle is replayed on the pack of its battle-server version, and `tools.replay_all` prints how many reproduce. |
| [sim/optimizer.md](sim/optimizer.md) | Formation optimizer (OPT): team search over the hosted engine, method and measured quality. |
| [second-machine.md](second-machine.md) | The PC (Ubuntu under WSL): where the project lives, and its run root for searches and gates by `scripts/pc.py`, on the PC itself or over SSH (ENV-8: verbs, allowed runs, refusals, equality checks, result paths, the gate); the native Windows root and the SMB share as the fallback (OPT-37). |

## Local browser (WEB)

| Document | What it covers |
|---|---|
| [../DESIGN.md](../DESIGN.md) | The design of the website: who decided what, the screens and their one idea, navigation, Home, the look on `theme-neutral`, where React runs. A change of a screen follows it or changes it first. |
| [web/README.md](web/README.md) | The local stage and hero browser (WEB-1, WEB-2): how to run `tools.web build`, `check` and `serve`; what each number is, which runtime owns it and how it was confirmed; the English text rules and their counts; replay and process safety. |
