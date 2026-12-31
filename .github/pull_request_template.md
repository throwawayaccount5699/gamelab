Work ID: <!-- PROTO-n / SRV-n / SIM-n / LD-n, or one line on what this does; without a row in the task queue this pull request is the claim -->

Depends on: <!-- #N for every PR this builds on or conflicts with; delete if none -->

Fixes: <!-- #N for each issue this closes; delete if none -->

### What and why

<!-- What was wrong or missing, and what this does about it. -->

### Tested

<!-- Commands run, on which build (platform, version, metadata sha256 prefix). Tag claims
     MEASURED (n runs) / READ IN CODE (where) / ASSUMED. Numbers only: no captures, dumps or schema files. -->

- Build:
- Before:
- After:
<!-- PROTO: descriptors found / frames decoded / catalog rows by status.
     SRV:   last message exchanged / screen reached, before and after.
     SIM:   "N of M recorded battles reproduce", before and after. -->

AI-assisted: <!-- yes/no; if yes, which models, and whether a separate reviewer agent checked it -->

Reviewer findings: <!-- how many the separate reviewer reported before this PR opened, and how many are fixed; "no reviewer" if none ran -->

### Checklist

- [ ] Based on current `main`; one topic, or a session's batch of finished items with one paragraph each.
- [ ] I searched open PRs for the same item and the files this touches. Related: #
- [ ] `python -I scripts/check_no_game_data.py` passes; no game data, captures or extracted schemas in code, fixtures, logs or this description.
- [ ] No time of day, rank, position or exact ranked score of an account (`docs/data-policy.md`, "Personal information", K9 and K13).
- [ ] Live requests only as AGENTS.md section 1 allows (the maintainer's own account, the client's own code path); nothing here works around protection.
- [ ] New rules are in their contract table (`docs/protocol/`, `docs/sim/rules.md`, `docs/design.md`) with how they were confirmed.
- [ ] A non-trivial fix has an entry in the notes, or without notes a paragraph here.
- [ ] No results of single runs, captures or accounts: evidence is a total (`docs/data-policy.md`, "Results stay private"). A reader checked every added doc and comment line against its two tiers: read N of N added lines, 0 in tier 1.
