# agentrator-hub

Run: `AGENTRATOR_NATS_URL=nats://127.0.0.1:4222 agentrator-hub --port 8787` (OpenAPI docs at `/docs`).

| Setting | Default | Meaning |
|---|---|---|
| `AGENTRATOR_NATS_URL` | `nats://127.0.0.1:4222` | Broker |
| `AGENTRATOR_DB` | `agentrator.db` | SQLite file |
| `AGENTRATOR_OFFLINE_AFTER` | `15` | Seconds without heartbeat before `offline` |
| `AGENTRATOR_FORGET_CLOSED_AFTER` | `600` | Seconds before an agent that left on purpose (closed terminal) is removed; `0` keeps them. Agents with queued commands stay. |
| `AGENTRATOR_API_TOKEN` | unset | If set, require `Authorization: Bearer <token>` (WebSocket: `?token=`) |
| `AGENTRATOR_NTFY_URL` | unset | ntfy topic URL for push when an agent is done, blocked or errors |
| `AGENTRATOR_NTFY_TOKEN` | unset | ntfy access token |

Main endpoints: `GET /agents`, `GET /projects`, `POST /agents/{id}/commands`, `POST /broadcast/commands`, `POST /teams`, `GET /tasks`, `GET /machines`, `GET /inventory/projects`, `POST /machines/{id}/agents` (start an agent in a terminal), `POST|DELETE /machines/{id}/accounts`, WebSocket `/events`, WebSocket `/agents/{id}/terminal` (live terminal).
