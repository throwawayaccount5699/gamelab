# Models

Which model does which work. AGENTS.md lists the seven agents; this page adds the rest. The main
thread starts at the model and effort of `.claude/settings.json`; for another row the user switches it.

| Work | Who | Model, effort |
|---|---|---|
| A plan for a multi-step item | planner, or the main thread | Fable, high |
| One planned step with its tests | builder | Opus, medium; high after two failures |
| One lookup | scout | Opus, low |
| A quick edit | the main thread | Opus, low |
| A finished change, seen fresh | reviewer | Opus, high |
| A second read of a finished branch | a Gemini child, read-only | Gemini Helium, high |
| Read-only work in parallel | Gemini children | Gemini Helium, medium |
| Thread titles and commit text in T3 | T3 text generation | GPT, low |

## Rules

- Fable plans. It is not a worker in a swarm or a workflow. A pstack panel may seat it, as
  [the pstack rule](../../.claude/rules/pstack-models.md) sets. `/setup-pstack` writes only the copy in the home folder: copy
  its change here. Maintainer, 2026-12-31: "keep the seat."
- An agent of another provider only reads and reports. The gates on tool calls (`.claude/hooks/`) run in Claude Code only;
  the git hooks (`.githooks/`) check commits and pushes from any agent. T3 has no read-only mode for a child: say in its
  brief that it changes nothing, and compare `git rev-parse HEAD` and `git status --ignored` before and after it. A write
  outside the worktree shows in neither.
- Ask for a Gemini child by name: `delegate_task` with target
  `{"providerInstanceId":"antigravity","model":"gemini-helium","options":{"thought_level":"high"}}`.
- When the Gemini quota is used up, the work goes to an Opus agent at medium. Nobody waits for the reset.
- The Gemini read adds findings. The Opus reviewer is still required.
