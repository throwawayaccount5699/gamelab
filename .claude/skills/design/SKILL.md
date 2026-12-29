---
name: design
description: Design one screen of the website in stages, with Hallmark, Astryx, 21st, Hairline and unslop.
argument-hint: "<screen> [direction | build | figure | polish]"
disable-model-invocation: true
---

# Design one screen

You send the `designer` agent once per stage and read only its short answer. Never load a design skill yourself. With a stage
named, start there.

1. **direction** (Hallmark). Skip it when `DESIGN.md` exists and fits the screen. **Then stop and show the maintainer the
   direction in five lines.** Go on after a yes: every later stage depends on it.
2. **build** (Astryx, with 21st to look at). Then run the site's build and tests yourself.
3. **figure** (Hairline). Only when `DESIGN.md` left a place for one.
4. **polish** (unslop).
5. **`reviewer`**, on the whole branch: the site's tests, `sloplint.mjs` of Hallmark on the result, phone and desktop
   screenshots against `DESIGN.md`. Defects go back to the stage that owns them, at most three rounds.

Every brief has these lines: `Stage:`, `Screen:`, `Data:` (which real data it shows), `Branch:` (of the stage before),
`Scope:`, `Done when:`. Run the stages one after another; two screens may run side by side once `DESIGN.md` is agreed.

End with screenshots, the branch and what is ready to ship, or with the open questions.
