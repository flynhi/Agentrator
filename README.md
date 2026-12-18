# Agentrator

A lightweight Agent Command & Dispatch Hub for AI agents that already run independently. It separates orchestration (commands and state) from execution (the agents' work) using a message broker and a thin API.

## Two apps

| | What it is | How to get it |
|---|---|---|
| **Agentrator Desktop App** | Windows app (Electron). Starts NATS, the hub and the connector in the background, shows the command center in its own window, sits in the tray, and raises native alerts when an agent needs you or finishes. | Installer from the **Desktop App** GitHub Actions run (artifact `Agentrator-Setup-windows`), or `cd desktop && npm install && npm start`. See [desktop/README.md](desktop/README.md). |
| **Agentrator Web App** | The same command center in any browser, served by the hub at `/ui/`. Installable (PWA) on a phone or PC; asks for the hub token when the hub has one. | Open `http://HUB:8787/ui/`, then "Install app" / "Add to Home Screen". Start the hub with `-Lan` (or the desktop setting) to reach it from your phone. |

Both apps use the same hub, so you can keep the Desktop App on your PC and use the Web App on your phone.

## Quick start on Windows (script)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start.ps1      # NATS + hub + dashboard + connector
# open http://127.0.0.1:8787/ui/      stop: Ctrl+C, then scripts\stop.ps1
```
Add `-Lan` to let your phone and other machines connect. LAN mode always requires a secret: the script makes one (kept in `.tools\lan-token.txt`), starts the broker and hub with it, and prints a phone link (`http://PC_IP:8787/ui/#token=…`) and the command for other PCs (`scripts\start.ps1 -ConnectorOnly -Nats nats://SECRET@PC_IP:4222`). In the Desktop App, turn on the network setting and use the tray's "Phone access…" for a QR code. Windows Firewall may ask to allow ports 8787 and 4222 on private networks.

## Docker (hub + broker)

`docker compose up -d`, then run a connector on each machine. `docker compose --profile demo up` adds simulated agents. (Not yet tested in this repo's CI.)

## Quick start (local)

```bash
nats-server &                                   # https://github.com/nats-io/nats-server
uv sync
(cd web && npm install && npm run build)        # dashboard, served by the hub
uv run agentrator-hub &                         # dashboard http://127.0.0.1:8787/ui/, API docs /docs
uv run agentrator-connector run                 # detect providers, bridge herdr agents
curl http://127.0.0.1:8787/inventory/projects   # every project from every provider
```

See [connector/README.md](connector/README.md) and [hub/README.md](hub/README.md).

Try the dashboard without real agents: `uv run python examples/demo_agents.py`.

Status: hub, dashboard (Web App), Desktop App, hand-offs between agents. See [STATUS.md](STATUS.md). Agents working on this repository start at [AGENTS.md](AGENTS.md).
