# Landscape: open-source tools for commanding and watching agents

Researched 2026-12-17. Licenses checked from each repo's LICENSE file.

## Primary references (owner's picks)
| Repo | What it is | License | What Agentrator takes |
|---|---|---|---|
| [herdrdev/herdr](https://github.com/herdrdev/herdr) | Two products: **Herdr App** with core CLI `hc` (what the owner runs; see [herdr-app.md](herdr-app.md)) and the Rust terminal runtime `herdr`. The TUI: for coding agents. Owns agent terminals, detects state (`working`, `blocked`, `done`, `idle`, `unknown`), connects several machines over SSH, local socket API and CLI (`agent list/get/prompt/wait/start`, event subscriptions, `pane report-agent`). | Apache 2.0 | **Execution-side adapter.** On machines that run herdr, the Agentrator connector reads agent state and sends prompts through herdr's CLI/socket API instead of re-implementing terminal state detection. Also borrow its state model and "never hunt for the stuck one" UX. |
| [pingdotgg/t3code](https://github.com/pingdotgg/t3code) | "Open-source control plane for coding agents" (TypeScript, Effect). One server drives Claude Code, Codex, OpenCode and any ACP agent; desktop, web, iOS and Android clients share the same threads; approve the next step from your phone; remote over LAN or Tailscale; worktree per thread with diff, commit and PR buttons. | MIT (code only; T3 name, logos and icons are trademarks) | **UI and UX reference** alongside omnigent: thread list, phone approval flow, remote access model. Its web app uses React, Tailwind 4 and zustand, so components port cleanly. Use our own branding and never imply affiliation. Also study its ACP provider layer as a future connector adapter. |
| [omnigent-ai/omnigent](https://github.com/omnigent-ai/omnigent) | Python meta-harness over many agent CLIs with a React web, desktop and mobile UI; policies, approvals, sandboxes. | Apache 2.0 | **Dashboard UI and components** (React 18, Vite, Tailwind 4, zustand, React Query). |

## Other options found
| Repo | Notes | License | Use |
|---|---|---|---|
| [dustinblack/agent-dashboard](https://github.com/dustinblack/agent-dashboard) | FastAPI + React dashboard to spawn and control agents across hosts, live PTY streams, OpenTelemetry token tracking. Closest in stack to our plan. | Apache 2.0 | Study its host agent and FastAPI layout for stage 01. |
| [MichaelCosby/clideck](https://github.com/MichaelCosby/clideck) | Dashboard for running and coordinating several CLI agents, with a plugin SDK. | MIT | Ideas for plugins and session coordination. |
| [keshrath/agent-desk](https://github.com/keshrath/agent-desk) | Desktop control center: terminals, dashboards, orchestration. | MIT | UI ideas only. |
| [vilmire/adhdev](https://github.com/vilmire/adhdev) | Self-hosted dashboard hub to monitor and control agents. | AGPL-3.0 | Look only. Copying code would force Agentrator to be AGPL. |
| [binwiederhier/ntfy](https://github.com/binwiederhier/ntfy) | Self-hostable push notifications to phone and desktop over HTTP. Widely used with Claude Code hooks. | Apache 2.0 / GPL-2.0 dual | **Phone push** when an agent finishes or is blocked. |
| [nats-io/nats-server](https://github.com/nats-io/nats-server) | Message broker with JetStream persistence. | Apache 2.0 | **Central broker** (already decided). |

## Resulting shape
`agent (any CLI) → herdr or hooks → Agentrator connector (one per machine) → NATS → hub API → dashboard + ntfy`
