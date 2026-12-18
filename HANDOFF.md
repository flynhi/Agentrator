# Hand-off procedure

Any agent (Claude Code, Codex, Gemini, a person) can pick Agentrator up from the files in this
repository alone, and leave it so the next one can continue without asking. Follow both checklists
every session.

## Start of session (5 minutes)

1. **Sync.** `git fetch origin && git checkout claude/project-thread-5pqgx1 && git pull --ff-only`.
   This branch is the default branch; there is no `main` yet. If `git status` shows local changes
   you did not make, stop and ask the owner before touching them.
2. **Read, in order:** [STATUS.md](STATUS.md) (state, *Next step*, open questions, last hand-off
   entry) → [AGENTS.md](AGENTS.md) (routes) → the active stage's `CONTEXT.md`
   ([stage 04](stages/04_own-terminals-and-apps/CONTEXT.md)) → [references/architecture.md](references/architecture.md)
   only if you will change subjects, APIs or decisions.
3. **Check the build is green before changing anything** (see *Commands*). If something already
   fails, write that in STATUS.md first, then fix or report it.
4. **Continue the *Next step* in STATUS.md** unless the owner asked for something else. If the
   owner's request conflicts with it, the owner wins; note the change in STATUS.md.

## End of session (always, even if unfinished)

1. Tests and builds you touched pass (re-run only what you changed; the full suite before pushing).
2. **STATUS.md:** add one dated line to *History* (what changed, test count), rewrite *Next step*
   and *Open questions* so they are true now, and add a line to *Hand-off log* (who, when, what is
   half-done, where to look).
3. New decision? One row in `references/architecture.md` → *Decisions*. New subject or API?
   Its *Message contract* section. One home per fact: don't repeat it elsewhere.
4. Commit with a message that says why, then `git push origin claude/project-thread-5pqgx1`.
5. If you changed `desktop/`, the "Desktop App" GitHub Actions workflow builds the installer
   (artifact `Agentrator-Setup-windows`); say so in the hand-off line.
6. Leave no processes you started running (hub, NATS, connector, terminal service, browsers).

## Safety rules (owner's PC and agents)

- Never type into, send keys to, dispatch to, or answer a permission prompt in the owner's agent
  terminals (Agentrator's or Herdr's) without the owner's explicit OK for that action. Read the
  screen first: a Gemini menu can read as "idle".
- Don't paste agents' reply text into chats or files; report states and outcomes.
- Starting a test agent on the owner's PC: use a test folder, send it nothing, tell the owner it
  is running and how to close it. Restarting the terminal service ends running agents: ask first.
- Secrets (LAN token, NATS URL with token) are never logged or committed; use `redact_url()`.
- Licenses: herdr (Apache-2.0) and omnigent (Apache-2.0) code may be adapted with attribution
  (`web/NOTICE`, `connector/NOTICE`); t3code is MIT but no T3 names or logos; **copy nothing from
  adhdev (AGPL)**.
- The owner's C: drive is often nearly full; check free space before big installs or builds.

## Commands

```bash
# one-time: uv (https://docs.astral.sh/uv/), Node 22, nats-server on PATH (or set NATS_SERVER_BIN)
uv sync
uv run pytest -q hub                       # hub + terminals + adapters (real nats-server)
(cd connector && uv run pytest -q tests)   # detection, providers, protocol
(cd web && npm ci && npm run build)        # dashboard -> web/dist (served by the hub at /ui/)
(cd desktop && npm ci && npm test)         # desktop logic tests
```

### Try it without real agents
```bash
nats-server -p 4222 &
uv run agentrator-hub &                                   # http://127.0.0.1:8787/ui/
mkdir -p /tmp/fake/bin && printf '#!/bin/sh\nexec %s -u %s "$@"\n' "$(uv run python -c 'import sys;print(sys.executable)')" "$PWD/hub/tests/fake_agent.py" > /tmp/fake/bin/claude && chmod +x /tmp/fake/bin/claude
PATH=/tmp/fake/bin:$PATH uv run agentrator-connector run --no-herdr   # New agent → Claude Code starts the fake
uv run python examples/demo_agents.py                     # optional: simulated SDK agents
```
`fake_agent.py` draws Claude-like screens: type `ask` for a permission question, anything else for a
short working turn.

### Owner's Windows PC
See [docs/windows-runbook.md](docs/windows-runbook.md): where it runs, how to update the Desktop App,
how to test there safely.

## Map

| Area | Where |
|---|---|
| Message contract, subjects, decisions | `references/architecture.md` |
| Hub API, WebSockets, store | `hub/src/agentrator_hub/{app,store}.py` |
| Connector CLI (`run`, `terminals`, `detect`, `herdr`, `hook`) | `connector/src/agentrator_connector/cli.py` |
| Own terminals, terminal service, accounts | `connector/src/agentrator_connector/terminals.py` |
| State detection rules | `connector/src/agentrator_connector/detect/` |
| Herdr / Herdr App bridge (optional) | `connector/src/agentrator_connector/herdr.py`, `references/herdr-app.md` |
| Provider and session discovery | `connector/src/agentrator_connector/providers.py`, `watchers.py` |
| Dashboard (Web App, PWA) | `web/src/` (`views/`, `components/`, `lib/{api,store,theme}.ts`) |
| Desktop App | `desktop/src/` (`main.cjs` window/tray/IPC, `services.cjs` processes) |
| Windows scripts | `scripts/start.ps1`, `stop.ps1`, `desktop-shortcut.ps1` |
| Tests | `hub/tests/`, `connector/tests/`, `desktop/test/` |

## Coordinating several agents at once

- One writer per file at a time. Say in STATUS.md *Hand-off log* which files you are changing if
  you will be away mid-task.
- Commit small and push often; on a rejected push, `git pull --rebase` your own commits only.
- Don't rewrite history on the shared branch.
