# Status

_Updated at the end of every session; see [HANDOFF.md](HANDOFF.md)._

## Goal
Agentrator: one place to see and steer coding agents (Claude Code, Codex, Gemini CLI, Antigravity, OpenCode,
Copilot, Kiro, …) across projects and machines: their state, tasks, hand-offs and teams. Since stage 4 it
also starts the agents itself, so Herdr is optional. See [CONTEXT.md](CONTEXT.md).

## Current state (2026-12-18)
- **Works:** hub (FastAPI + NATS + SQLite), connector with provider/session discovery, Herdr App bridge,
  own terminals (New agent, live Terminal tab, Terminals page with 5 layouts, state detection from screen,
  close), accounts (several Claude/Codex logins, names "<account> #n"), tasks with "start after" hand-offs
  and teams, Web App (PWA, sign-in, light/dark), Desktop App (Windows installer, tray, alerts, LAN + phone QR,
  desktop shortcut, agents survive app restarts via the terminal service, offers to apply updates to it).
- **Verified on the owner's Windows PC:** Desktop App installed per user with shortcuts; own-terminal Claude
  Code started and showed "Needs you" on its folder-trust question; agents survived an app restart; layouts,
  theme switch and Accounts screen present. Real dispatch to Antigravity through Herdr worked earlier.
- **Tests:** `uv run pytest -q hub` 24, `connector` 19, desktop 4; web build clean (bundle-size warning only).

## Next step
1. On the owner's PC: update to the latest commit, let the app replace the outdated terminal service, add a
   second Claude account and sign it in (owner does the sign-in), then run one small real task through an
   own-terminal agent with the owner's OK. Record results here.
2. Code-split the dashboard (xterm.js made the bundle 612 KB) with a dynamic import of the terminal view.
3. Decide with the owner whether to create a `main` branch (an open question since stage 1).

## Open questions
- Gemini CLI states: its sign-in fails on the owner's PC, so screen rules for Gemini are unconfirmed.
- Detection rules for tools other than Claude Code and Antigravity have not been seen on the owner's screens.
- LAN mode on/off changes the broker secret; agents in the terminal service lose their connection until
  the service restarts (documented; could pass the new URL to the service instead).
- Herdr App adapter: Codex, OpenCode, Copilot, Kiro reporting through Herdr unchecked (less important now).

## Blockers
None.

## Hand-off log
- 2026-12-18 16:10 (Claude, cloud session): wrapped up stages 1–4. Docs restructured (HANDOFF.md, stage 04,
  architecture subjects/decisions). The owner's PC session writes `docs/windows-runbook.md` and builds the
  final installer. Nothing half-done in code.

## History
- 2026-12-17: Workspace set up with the agent-architect `work-start` method (AGENTS.md, CONTEXT.md, stage contracts, references). Skill copied from flynhi/agent-architect at commit e1178f4 into `.claude/skills/work-start/`.
- 2026-12-17: Researched herdr, omnigent and similar tools; see [references/landscape.md](references/landscape.md). herdr adopted as execution-side adapter, ntfy for push.
- 2026-12-17: Stage 01 hub core built: `hub/` (FastAPI, NATS, SQLite, ntfy), `connector/` (SDK, herdr bridge, hooks, provider auto-detection with combined projects and sessions). 20 tests pass with a real nats-server (`uv run pytest`).
- 2026-12-17: Read-only study of Herdr App on the owner's PC ([references/herdr-app.md](references/herdr-app.md)); bridge now supports `hc`, including its live event stream. Antigravity detection, session reading and live working/done tracking added; Codex and OpenCode readers updated to the formats on the owner's PC. Gemini CLI sessions read and its state guessed from its window title. 28 tests pass.
- 2026-12-17: Stage 02 dashboard built in `web/` (Agents, Projects, Fleet views; live over WebSocket; desktop alerts). Served by the hub at `/ui/`. Checked with Playwright against `examples/demo_agents.py`; no console errors.
- 2026-12-18: Stage 03 run on the owner's PC (C:\Projects\Agentrator-run) with `scripts\start.ps1`: 2 Herdr App agents (Antigravity blocked, Gemini idle), 65 projects, 362 sessions, pause/resume verified without touching terminals. Fixed: agent names from app not title, stale state messages on re-register, claude-mem observer folders hidden, path casing, recent activity on load, quiet NATS retry. 29 tests pass.
- 2026-12-18: hub publishes `agentrator.machines.rescan` on start; `connector run` answers with a fresh inventory, so a hub restart no longer shows stale projects until the 5-minute rescan. 31 tests pass. Real dispatch test pending: t9 (Antigravity) waits on a permission prompt, t10 (Gemini) has a menu open.
- 2026-12-18: real dispatch verified on Elvin's PC: Antigravity t15 got a read-only task from the hub API; working in 0.3 s, done in 19 s, task marked done. Fixed after: frozen "Sign in required" in agent metadata; task text sent as `text` now stored. Note: Antigravity defaults to Auto mode (may run commands without asking).
- 2026-12-18: Stage 4 "start after": a dispatch with `after_task` waits (task status `waiting`) until that task is done, then is sent; if it fails, followers are `skipped`. Dashboard composer has a "Start after" picker; tasks show what they wait on. Closed agents are removed after 10 min. Provider icons in the UI. 33 tests.
- 2026-12-18: Two apps. Web App: the dashboard is an installable PWA (manifest, service worker) with a hub sign-in screen (token, hub address). Desktop App (`desktop/`, Electron): runs NATS + hub + connector, tray, native alerts, settings (local or remote hub), Windows installer via `.github/workflows/desktop.yml`. Tested here under Xvfb; not yet run on Windows.
- 2026-12-18: Real hand-off test on the PC found that a permission prompt counted as "done" (Antigravity bumps its turn when it asks). Fixed: a dispatched task finishes only when the agent is back at idle/done; Herdr "error" fails the task (follow-ups are skipped). Quiet status-only agents (watchers) expire after 2 h. 35 tests.
- 2026-12-18: LAN mode is secret-protected: NATS `--auth` + hub API token from one generated secret (start.ps1 `.tools\lan-token.txt`, Desktop App settings). Phone link `/ui/#token=…` signs the Web App in; Desktop tray "Phone access…" shows a QR code. NATS errors log one line (no tracebacks) and broker secrets are redacted in logs.
- 2026-12-18: Agentrator runs agents itself (Herdr optional). `connector run` starts a TerminalHost: "New agent" in the dashboard (or `POST /machines/{id}/agents`) opens an agent tool in a pseudo-terminal on that machine (ConPTY via pywinpty on Windows, pty elsewhere). Its screen is read with pyte and herdr's detection rules (vendored in `connector/.../detect/manifests`, Apache-2.0) to tell working / needs you / idle; a task finishes when the agent settles back at its prompt. Dashboard: Terminal tab (xterm.js, type and answer prompts), Terminals grid, Close button, "Start an agent here" in Projects. `--no-terminals` turns it off. 40 tests. Not yet run on Windows (ConPTY path untested here).
- 2026-12-18: Light / Dark / System theme switch in the dashboard top bar (remembered; terminal colors follow; Desktop App title bar and own screens follow via `theme:set`). Desktop shortcut: installer creates desktop + Start menu shortcuts; source runs use `scripts\desktop-shortcut.ps1`.
- 2026-12-18: Terminals page layout buttons (one at a time, tiles, side by side, stacked, free draggable/resizable windows; remembered). Agents now survive app restarts: the Desktop App runs `agentrator-connector terminals`, a detached service that owns the terminals, steps aside if one is running, reconnects to the broker and re-registers agents (also on the hub's rescan). `connector run --terminals-service` only advertises the tools. Tray: "End all agents started here…". Known gap: turning LAN mode on/off changes the broker secret, so end all agents first.
- 2026-12-18: Accounts: several logins of Claude Code (`CLAUDE_CONFIG_DIR`) or Codex (`CODEX_HOME`) on one PC, each with its own folder under `~/.agentrator/accounts` (list in `~/.agentrator/accounts.json`, `AGENTRATOR_HOME` overrides). Chosen or added in New agent; hub API `POST/DELETE /machines/{id}/accounts`. Agents are named "<account or tool> #n" (lowest free number). Terminals hides offline agents. Desktop skips `uv sync` when nothing changed (faster start).
- 2026-12-18: Terminal service reports a code fingerprint; after an update the Desktop App replaces it quietly when no agents run, otherwise asks (Restart now / Later, tray item). Pid file so a fresh start doesn't wait. Docs restructured for hand-offs.
- 2026-12-18: Checked on the owner's Windows PC at ed73ec0: Desktop App installer built and installed per-user (Desktop + Start menu shortcuts); own terminals, restart survival, terminal layouts, themes and the Accounts dialog work. Windows tests: 33 pass, 5 skip, 5 fail (`hub/tests/test_adapters.py` uses a `#!/bin/sh` fake `hc`). How to update, test and hand off on that PC: [docs/windows-runbook.md](docs/windows-runbook.md).
