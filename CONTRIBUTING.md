# Contributing

This repository is published for reference and **takes no outside contributions**: issues are off, pull requests from
outside are closed, and there is no support. Fork it freely ([LICENSE](LICENSE)). The rest of this file is for the
collaborators, the people and agents with write access.

## Rules

A few rules keep the project safe to host:

- **No game data, ever**: no game files, executables, archives, extracted or converted assets, dumps, screenshots,
  or reports and logs that quote them. `.gitignore` blocks the common types, and the pre-commit hook and CI check
  file contents. See [docs/data-policy.md](docs/data-policy.md).
- **No personal information**: no names, logins, mail addresses, home paths or machine names, in files, commits, issues
  or pull requests. See [docs/data-policy.md](docs/data-policy.md#personal-information).
- **No results of single runs, captures or accounts**: the repository says how the game, the tools and the formats work,
  and gives evidence as totals ("37 of 40 battles reproduce"). What must never be in it, and what
  to leave out of new text, is in
  [docs/data-policy.md](docs/data-policy.md#results-stay-private).
- **Live servers**: allowed since the maintainer's decision of 2026-12-06, with requests built by the client's own
  code path (AGENTS.md, section 1). FairPlay decryption and certificate-pinning are out of scope. Keys are never committed. See [AGENTS.md](AGENTS.md#1-hard-rules) for the full
  protection scope and maintainer decisions.
- Short excerpts needed to explain a format (a few header bytes, one record layout) are fine in docs and comments.

## Before you start

1. Run `sh scripts/install_hooks.sh` once. It points git at `.githooks/`, so the data check runs on every commit and
   the personal check on every commit and push. When the clone has no identity of its own it sets your GitHub login and noreply address (from `gh`;
   without `gh` it prints how to do it by hand). Commit with `TZ=UTC` in the environment, for example
   `TZ=UTC git commit`: git has no setting for the time zone, and the hooks and CI refuse any other.
   `git rebase --apply`, and the author that a cherry-pick or rebase copies, are caught at push, not at commit.
2. Collaborators claim the work by opening a draft pull request: the work ID, or a one-line description for something without one, in
   its title, and your plan in its text. Check the open pull requests for the same item first. (The maintainer's own
   sessions claim in a private coordination issue instead: [AGENTS.md](AGENTS.md#4-claim-before-you-start).)
3. Found something that needs doing but won't do it yourself? Say so in a pull request comment, starting
   `finding: <one line>`, with where it is and why it matters.
4. When two pull requests overlap anyway, the one that lands first is merged and the other is asked to rebase or
   close.

## Working on the code

- Work IDs: `PROTO-n` (protocol catalog), `SRV-n` (offline server), `SIM-n` (battle simulator), `LD-n` (open
  questions, kept in the maintainer's private notes).
- Tests run without game data (see [AGENTS.md](AGENTS.md#6-test-without-the-game-first)). A test that needs real
  data looks in `afk-game/` / `afk-work/` beside the repo (`gamelab.paths`) and skips when it is not there. Never copy or commit those files.
- A new rule goes into its contract table with how it was confirmed: protocol rules in
  `docs/protocol/transport.md` or `messages.md`, battle formulas in `docs/sim/rules.md`, parser rules in
  `docs/design.md`.
- Simulator changes report "N of M recorded battles reproduce" before and after. Server changes report how far the
  client gets.
- A non-trivial fix gets a dated entry in the notes (`scripts/notes.py add journal FILE`), giving the symptom, the
  numbers, the cause and the fix. Without a notes checkout, write a paragraph in the pull request instead.
- A measurement goes in the notes too (`scripts/notes.py add findings FILE`), with the machine, the data version and the
  number of runs. Without one, the pull request gives the total it supports.

## AI-assisted contributions

Read [AGENTS.md](AGENTS.md) before letting an agent edit the repository.

- **Match the model and the effort to the work.** Opus does lookups at low effort, implements planned steps and
  reviews at medium, and orchestrates: it sends out the steps and retries at high effort a step that failed twice.
  The top tier (Fable, high effort) only designs and plans: it writes the plan of a multi-step item before anything
  is built, and revises it when the evidence contradicts it.
  The agent definitions in `.claude/agents/` set this up for Claude Code.
- **Use a separate reviewer.** Have a second agent session (Opus or above, fresh context) review AI-written changes
  before you open a pull request, and say in it how many findings the reviewer reported and how many you fixed.
- **Disclose and verify.** Say in the pull request that it was AI-assisted, which models were used, and what you
  ran.
- Agents follow [docs/agent_collaboration.md](docs/agent_collaboration.md): evidence tags, three runs before a
  number is claimed, and `CORRECTION` instead of a silent edit.

## Pull requests

- One topic per pull request, based on current `main`. The maintainer's own sessions publish a batch of finished items as one
  pull request instead: the item IDs in the title, one short paragraph per item with its claim
  ([AGENTS.md](AGENTS.md), section 3).
- Fill in the [template](.github/pull_request_template.md): the claim, `Depends on:`, `Fixes:`, what you tested with
  before and after numbers, and whether it was AI-assisted.
- `scripts/publish.py item BRANCH --message FILE --body-file FILE` publishes a finished branch as one commit and opens its
  pull request, after the checks for game data and personal information. `scripts/publish.py comment PR FILE` comments on it.
- A published branch is never rewritten: a fix goes on top (`--fix`). When `main` has moved on, rebase the unpublished branch
  and publish it under a new name.
- Write `#12` for a pull request or issue, not its URL: the URL holds the owner's login. Numbers and commit ids in text written
  before this repository do not refer to it ([docs/README.md](docs/README.md)).

## Maintainer quick guide

**Before you start:** read every comment. Check the head commit right before you act.

**Is it mergeable?**
- It is claimed by its author. It covers one topic, or is a session's batch of finished items, and is not a duplicate.
- It has a test that fails on `main` and passes with the change.
- It contains no game data: `python -I scripts/check_no_game_data.py`.
- It holds nothing personal: `python3 -I scripts/check_personal.py`.
- Its counts are no lower than before (descriptors found, frames decoded, battles reproduced).

**Then:** merge it with `scripts/publish.py land PR` (a fast-forward push, never GitHub's button) and a one-line comment saying what you ran. If it is not ready, list each blocker on its own
line. Close a duplicate kindly, with a link to what landed.

**Don't** merge your own pull request (except to fix a regression a merge just caused, or a session's own finished work as
[AGENTS.md](AGENTS.md), section 3 allows), post game content, or forget to disclose AI use.
