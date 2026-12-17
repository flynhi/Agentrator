# Agentrator

A lightweight Agent Command & Dispatch Hub for AI agents that already run independently. It separates orchestration (commands and state) from execution (the agents' work) using a message broker and a thin API.

## Quick start on Windows

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start.ps1      # NATS + hub + dashboard + connector
# open http://127.0.0.1:8787/ui/      stop: Ctrl+C, then scripts\stop.ps1
```
Add `-Lan` to let other machines and your phone connect, and on those machines run `scripts\start.ps1 -ConnectorOnly -Nats nats://THIS_PC:4222`.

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

Status: hub core and dashboard done; end-to-end setup next. See [STATUS.md](STATUS.md). Agents working on this repository start at [AGENTS.md](AGENTS.md).
