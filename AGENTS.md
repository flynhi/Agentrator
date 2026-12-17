# Agentrator

Agentrator is a lightweight **Agent Command & Dispatch Hub** (an "agent conductor") for AI agents that already run independently, in different projects or the same project, on the same machine or different machines. It separates **orchestration** (sending commands, tracking state) from **execution** (agents doing the work), using a central message broker and a thin API so agents can be added, paused, or restarted without breaking the rest of the system.

## Start here
1. Read [STATUS.md](STATUS.md) for the current goal, the next step, and open questions.
2. Read [CONTEXT.md](CONTEXT.md) to route to the active build stage, then read only that stage's `CONTEXT.md`.
3. Workspace method: [.claude/skills/work-start/SKILL.md](.claude/skills/work-start/SKILL.md). Claude Code can run it as `/work-start`; other agents should read that file before starting.

## Routes
| If the task is... | Read / work in... |
|---|---|
| Build the broker, API, and agent connector | [stages/01_hub-core/CONTEXT.md](stages/01_hub-core/CONTEXT.md) |
| Build the web dashboard | [stages/02_dashboard/CONTEXT.md](stages/02_dashboard/CONTEXT.md) |
| Prove the system end to end | [stages/03_end-to-end/CONTEXT.md](stages/03_end-to-end/CONTEXT.md) |
| Change the architecture or a decision | [references/architecture.md](references/architecture.md) |

## Shared references
- [references/architecture.md](references/architecture.md): principles, components, message contract, and recorded decisions.
- [references/ui-reference.md](references/ui-reference.md): what to adapt from omnigent's UI and the license rules for doing so.
- [references/herdr-app.md](references/herdr-app.md): how Herdr App's `hc` CLI behaves, observed on the owner's PC.
- [references/landscape.md](references/landscape.md): researched open-source tools, licenses, and what Agentrator takes from each.

## Rules for every agent
- Keep one home per fact. Decisions go in `references/architecture.md`; progress goes in `STATUS.md`.
- Before ending a session, update `STATUS.md` (completed, next step, blockers) so another agent can resume from files alone.
- Do not pass a stage whose check fails to the next stage.
