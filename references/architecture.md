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
| Connector (`connector/`) | One small Python process per machine (`agentrator-connector run`). It detects installed agent tools and their projects/sessions, reports agent state and delivers commands. Agent sources: **own terminals** (default; see below), **herdr** (optional; Herdr App via `hc`, see `herdr-app.md`, or the herdr TUI), **hooks** (Claude Code / Codex hooks), **session watchers** (status only) and the **SDK** (Python agents import it). |
| Terminal host / service (`connector/.../terminals.py`) | Starts agent tools in pseudo-terminals (ConPTY via pywinpty on Windows, pty elsewhere), keeps each screen in a terminal emulator (pyte) and reads it with the detection rules in `connector/.../detect/` (herdr's manifests, Apache-2.0) to tell working / blocked / idle. Streams the raw terminal to the hub. Runs inside `connector run`, or as the long-lived `agentrator-connector terminals` service (Desktop App) so agents survive app restarts. |
| Desktop App (`desktop/`) | Electron app for Windows: starts broker, hub, connector and the terminal service, tray, native alerts, settings, LAN/phone access. |
| Notifier | Sends phone and desktop push through ntfy when an agent finishes, is blocked, or fails. |
| Dashboard (`web/`) | Agent list with live status, command composer, task timeline. |

## Message contract (final for v0.1, code: `connector/src/agentrator_connector/protocol.py`)
Subjects (`<id>` matches `[A-Za-z0-9_-]{1,64}`):
- `agentrator.agents.<id>.cmd`: hub to agent. Commands: `dispatch` {task_id, instructions}, `prompt` {text}, `pause`, `resume`, `restart`, `cancel` {task_id?}, `join_team` {team, members, instructions}.
- `agentrator.agents.<id>.events`: agent to hub. Events: `registered`, `deregistered`, `heartbeat`, `state_changed`, `command_ack` {status: accepted, rejected, done, failed}, `task_started`, `task_progress`, `task_done`, `task_failed`.
- `agentrator.machines.<id>.inventory`: connector to hub. Detected providers, projects and sessions on one machine, plus `launchable` (tools it can start) and `accounts` (plain JSON, not an envelope).
- `agentrator.machines.rescan`: hub to every connector, on hub start. Connectors resend inventory; terminal hosts re-register their agents.
- `agentrator.machines.<id>.launch` (request/reply): `{provider, cwd, cols, rows, account?}` → `{ok, agent_id}`. Starts an agent in a new terminal.
- `agentrator.machines.<id>.accounts` (request/reply): `{op: list|add|remove, ...}` → `{ok, accounts}`.
- `agentrator.machines.<id>.terminals` (request/reply): terminal service control, `{op: ping|stop}` → `{ok, pid, agents, version}`.
- `agentrator.terminals.<agent>.out` (raw bytes, agent → viewers), `.in` (keystrokes), `.resize` `{cols, rows}`, `.snapshot` (request/reply: JSON header line + scrollback bytes).

Commands also include `close` (end an agent Agentrator started; its terminal closes). Hub API for terminals: `POST /machines/{id}/agents`, `POST|DELETE /machines/{id}/accounts`, WebSocket `/agents/{id}/terminal` (binary out; JSON `{type: input|resize}` in; token as `?token=`).

Every agent message is JSON: `{ "id", "type", "agent_id", "ts", "command_id", "payload" }`. A command's `id` is its command id; acks carry it as `command_id`.

Fan-out (broadcast, teams) is done by the hub, one command per agent, so every delivery is tracked.

Agent states follow herdr's model plus hub-level states: `working`, `blocked` (needs a decision), `done` (finished, not yet seen), `idle`, `paused`, `offline`, `error`, `unknown`.

Delivery rules:
- Work commands (`dispatch`, `prompt`, `join_team`) to a paused or offline agent are stored as `queued` and sent on resume or reconnect.
- Pause is remembered by the hub; an agent that restarts is paused again.
- Agents that heartbeat are marked `offline` after `AGENTRATOR_OFFLINE_AFTER` seconds (or 3 missed beats). Hook agents send no heartbeats and are never timed out.

Agents are grouped by **project** (folder name) and **machine**, so several agents on one project show together.

## Decisions
| Date | Decision | Why |
|---|---|---|
| 2026-12-17 | NATS (core, no JetStream) as the broker | Single small binary, built for multi-machine messaging. Durability for offline agents is the hub's `queued` commands in SQLite, which keeps the broker config-free. |
| 2026-12-17 | Python + FastAPI for hub and connector | Most agent frameworks are Python; FastAPI gives REST, WebSocket, and OpenAPI with little code. |
| 2026-12-17 | SQLite for hub state | No extra service; enough for a single hub. Revisit if several hubs are needed. |
| 2026-12-17 | Dashboard adapted from omnigent's web UI, UX ideas from herdr | Owner's request; see `ui-reference.md` for license rules. |
| 2026-12-17 | herdr as the preferred execution-side adapter | It already detects agent state for many CLIs and exposes prompt/wait via CLI and socket API; avoids rebuilding terminal detection. |
| 2026-12-17 | t3code added as a UI/UX reference (MIT, no T3 branding) | Owner's request; strong phone approval and multi-client UX. |
| 2026-12-17 | Bridge supports Herdr App (`hc`) first, herdr TUI second | Owner's PC runs Herdr App, which has a different CLI and JSON shape than the TUI. |
| 2026-12-17 | ntfy for push notifications | Self-hostable, phone apps exist, simple HTTP publish. |
| 2026-12-17 | No AGPL code copied (e.g. adhdev) | Keeps Agentrator's license choice open. |
| 2026-12-17 | Providers are auto-detected by the connector (`agentrator-connector run`) | Owner wants the easiest setup: scan PATH and known data folders, read session files for Claude Code, Codex, OpenCode, Gemini CLI, and publish one combined project list per machine. |

| 2026-12-18 | Two apps: Web App (PWA served by the hub) and Desktop App (Electron, not Tauri) | Owner's request. Electron builds in GitHub Actions; the owner's C: drive is nearly full, so no local Rust toolchain. |
| 2026-12-18 | LAN mode always uses a secret (NATS `--auth` + hub API token) | Anyone on the network could otherwise type into agents. |
| 2026-12-18 | Agentrator runs agents in its own terminals; Herdr becomes optional | Owner wants every Herdr feature inside Agentrator. Detection rules are herdr's (Apache-2.0, vendored with license); pyte (LGPL) is used unmodified as a library; xterm.js (MIT) in the dashboard. |
| 2026-12-18 | A dispatched task finishes only when the agent is back at rest (idle after working, settled 1.5 s) | A permission prompt bumped Antigravity's turn and released hand-offs too early. |
| 2026-12-18 | Terminals live in a detached service in the Desktop App | Agents must survive app restarts and updates. The app offers to restart an outdated service (ends its agents) instead of doing it silently. |
| 2026-12-18 | Accounts = separate settings folders (`CLAUDE_CONFIG_DIR`, `CODEX_HOME`) per login; agents named "<account or tool> #n" | Owner runs several Claude accounts; naming rule is the owner's. |

## Hand-offs ("start after")
`POST /agents/{id}/commands` with `{"type":"dispatch","payload":{"instructions":"...","after_task":"<task id>"}}`
holds the task (`waiting`) until that task is `done`, then delivers it like any
dispatch (still queued if the agent is paused or offline). If the earlier task
fails or is rejected, the follower and its own followers become `skipped`.
Unknown `after_task` → 404; an already failed one → 409.
