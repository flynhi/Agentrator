# Agentrator build workflow

## Outcome
A working hub where independently running agents register, receive commands (dispatch, pause, resume, restart), report state, and appear live on a dashboard; and, since stage 4, Agentrator starts the agents itself in its own terminals.

## Route
Stages run in order; each stage's output is the next stage's input.
1. Hub core: broker, API, agent connector. [stages/01_hub-core/](stages/01_hub-core/CONTEXT.md)
2. Dashboard: web UI over the hub API. [stages/02_dashboard/](stages/02_dashboard/CONTEXT.md)
3. End to end: sample agents plus one-command startup. [stages/03_end-to-end/](stages/03_end-to-end/CONTEXT.md) (done)
4. Own terminals (no Herdr needed), Desktop and Web Apps, accounts. [stages/04_own-terminals-and-apps/](stages/04_own-terminals-and-apps/CONTEXT.md) (active)

Stages 1 to 3 are done; their folders describe how those parts were built and checked.

## Shared references
- `references/architecture.md`: stable design and decisions, used by every stage.
- `references/ui-reference.md`: used by stage 02 only.

## Where code lives
- `hub/`: API server and state store (Python, FastAPI).
- `connector/`: small Python package an existing agent uses to join the hub.
- `web/`: dashboard (React, Vite, Tailwind).
- `examples/`: sample agents (`demo_agents.py`) for trying the dashboard.
- `desktop/`: Agentrator Desktop App (Electron, Windows installer via `.github/workflows/desktop.yml`).
- `scripts/`: `start.ps1` / `stop.ps1` (run from source on Windows), `desktop-shortcut.ps1`.
- `docs/`: runbooks (owner's Windows PC).

## Current state
See [STATUS.md](STATUS.md).
