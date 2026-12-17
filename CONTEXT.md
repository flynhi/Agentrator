# Agentrator build workflow

## Outcome
A working hub where independently running agents register, receive commands (dispatch, pause, resume, restart), report state, and appear live on a dashboard.

## Route
Stages run in order; each stage's output is the next stage's input.
1. Hub core: broker, API, agent connector. [stages/01_hub-core/](stages/01_hub-core/CONTEXT.md)
2. Dashboard: web UI over the hub API. [stages/02_dashboard/](stages/02_dashboard/CONTEXT.md)
3. End to end: sample agents plus one-command startup. [stages/03_end-to-end/](stages/03_end-to-end/CONTEXT.md)

## Shared references
- `references/architecture.md`: stable design and decisions, used by every stage.
- `references/ui-reference.md`: used by stage 02 only.

## Where code lives
- `hub/`: API server and state store (Python, FastAPI).
- `connector/`: small Python package an existing agent uses to join the hub.
- `web/`: dashboard (React, Vite, Tailwind).
- `examples/`: sample agents and docker-compose for stage 03.

## Current state
See [STATUS.md](STATUS.md).
