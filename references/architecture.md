# Architecture

## Principles
- **Orchestration is separate from execution.** The hub never runs agent work; it sends commands and records state. Agents do the work wherever they already run.
- **Loose coupling through the broker.** Agents talk to the broker, never to each other directly. No agent hardcodes another agent's address or existence.
- **Agents come and go safely.** Adding, pausing, restarting, or losing an agent must not break the hub or other agents. Missed heartbeats mark an agent offline; they don't crash anything.
- **Lightweight.** Few moving parts, small binaries, runnable on one laptop and across several machines.

## Components
| Component | Job |
|---|---|
| Broker (NATS with JetStream) | Carries commands, events, and heartbeats between the hub and agents across machines; JetStream keeps commands for agents that are briefly offline. |
| Hub API (`hub/`) | REST API for people and the dashboard, plus a WebSocket stream of live events. Keeps the agent registry and task history in SQLite. |
| Connector (`connector/`) | One small Python process per machine. It discovers agents and reports their state, and delivers commands. Adapters: **herdr** (preferred; uses `herdr agent list/get/prompt/wait` and event subscriptions), **hooks** (Claude Code / Codex hooks for agents not under herdr), and **SDK** (Python agents import it directly). |
| Notifier | Sends phone and desktop push through ntfy when an agent finishes, is blocked, or fails. |
| Dashboard (`web/`) | Agent list with live status, command composer, task timeline. |

## Message contract (draft, to finalize in stage 01)
Subjects (`<id>` is a stable agent id chosen at registration):
- `agentrator.agents.<id>.cmd`: hub to agent. Commands: `dispatch` (start a task), `prompt` (send text to a running agent), `pause`, `resume`, `restart`, `cancel`, `join_team` (tell an agent to coordinate with named agents on a shared project).
- `agentrator.agents.<id>.events`: agent to hub. Events: `registered`, `heartbeat`, `state_changed`, `task_started`, `task_progress`, `task_done`, `task_failed`.
- `agentrator.broadcast.cmd`: hub to every agent, for fleet-wide commands.

Every message is JSON: `{ "id", "type", "agent_id", "ts", "payload" }`. Commands carry a `command_id`; agents acknowledge with an event referencing it.

Agent states follow herdr's model plus hub-level states: `working`, `blocked` (needs a decision), `done` (finished, not yet seen), `idle`, `paused`, `offline`, `error`, `unknown`.

Agents are grouped by **project** (repo or folder) and **machine**, so several agents on one project show together.

## Decisions
| Date | Decision | Why |
|---|---|---|
| 2026-12-17 | NATS (JetStream) as the broker | Single small binary, built for multi-machine messaging, request/reply and durable streams. |
| 2026-12-17 | Python + FastAPI for hub and connector | Most agent frameworks are Python; FastAPI gives REST, WebSocket, and OpenAPI with little code. |
| 2026-12-17 | SQLite for hub state | No extra service; enough for a single hub. Revisit if several hubs are needed. |
| 2026-12-17 | Dashboard adapted from omnigent's web UI, UX ideas from herdr | Owner's request; see `ui-reference.md` for license rules. |
| 2026-12-17 | herdr as the preferred execution-side adapter | It already detects agent state for many CLIs and exposes prompt/wait via CLI and socket API; avoids rebuilding terminal detection. |
| 2026-12-17 | ntfy for push notifications | Self-hostable, phone apps exist, simple HTTP publish. |
| 2026-12-17 | No AGPL code copied (e.g. adhdev) | Keeps Agentrator's license choice open. |
