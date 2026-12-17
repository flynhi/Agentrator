# 01_hub-core — broker, hub API, and agent connector

## Inputs
- Reference (stable): `references/architecture.md` (principles, components, message contract, decisions)
- Working (this run): none; this is the first build stage.

Do not load: `stages/02_dashboard/`, `stages/03_end-to-end/`, `references/ui-reference.md`, `.claude/skills/` beyond the work-start skill.

## Process
1. Finalize the message contract in `references/architecture.md` (subjects, JSON shape, states). Record any change in its Decisions table.
2. Build `hub/`: FastAPI app that connects to NATS, keeps the agent registry and task history in SQLite, marks agents offline after missed heartbeats, and exposes:
   - `GET /agents`, `GET /agents/{id}`, `GET /agents/{id}/tasks`
   - `POST /agents/{id}/commands` (dispatch, pause, resume, restart, cancel) and `POST /broadcast/commands`
   - `GET /events` WebSocket streaming every agent event
3. Build `connector/`: Python package with an `AgentConnector` class (register, heartbeat loop, command handlers via decorators, task progress reporting) and a CLI sidecar mode that wraps an existing command-line agent.
4. Add tests with pytest, using a real NATS server (`nats-server -js`) started by a fixture.
5. Update `STATUS.md`.

## Outputs
- `hub/`: server code, `pyproject.toml`, tests.
- `connector/`: package code, tests, short README with a 10-line usage example.
- `references/architecture.md`: finalized message contract.

## Check
`pytest` passes, including a test where two connector agents register, one is paused, a task dispatched to the other completes, and the paused agent's state shows `paused` from `GET /agents`.
