# 04_own-terminals-and-apps — Herdr-free agents, Desktop and Web Apps

Agentrator starts and watches agents itself, and ships as two apps. Active stage since 2026-12-18.

## Inputs
- Working: `connector/src/agentrator_connector/terminals.py` (terminal host, terminal service, accounts),
  `connector/src/agentrator_connector/detect/` (state rules; manifests vendored from herdr, see its README),
  `hub/src/agentrator_hub/app.py` (launch, accounts, terminal WebSocket),
  `web/src/components/{LiveTerminal,NewAgentDialog}.tsx`, `web/src/views/{TerminalsView,AgentDetail}.tsx`,
  `desktop/src/{main,services}.cjs`.
- Reference: `references/architecture.md` (subjects, decisions), `docs/windows-runbook.md` (owner's PC).

## Process
1. Change code; keep the subjects and naming rules in `references/architecture.md` in step.
2. Tests: `uv run pytest -q hub` and `cd connector && uv run pytest -q tests` (needs `nats-server` on PATH;
   `hub/tests/fake_agent.py` draws Claude-like screens), `cd desktop && npm test`, `cd web && npm run build`.
3. UI changes: check with Playwright against a local hub, connector and the fake agent (see HANDOFF.md
   "Try it without real agents"), light and dark.
4. Windows-only paths (ConPTY, installer, terminal service detaching) are checked on the owner's PC per
   `docs/windows-runbook.md`, never by typing into the owner's agents.

## Outputs
Pushed commits; `STATUS.md` updated; installer from the "Desktop App" workflow when `desktop/` changes.

## Check
All suites pass; on the owner's PC New agent starts a tool, its state shows (a first-run trust question
shows as "Needs you"), and agents survive a Desktop App restart.
