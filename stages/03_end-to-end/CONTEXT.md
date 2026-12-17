# 03_end-to-end — sample agents and one-command startup

## Inputs
- Working (this run): `hub/`, `connector/`, `web/` from stages 01 and 02
- Reference (stable): `references/architecture.md`

Do not load: omnigent source, `references/ui-reference.md`.

## Process
1. Write two sample agents in `examples/` in separate folders, each a standalone process using `connector/`; one wraps an existing CLI tool through sidecar mode.
2. Add `docker-compose.yml` at the repo root starting NATS, the hub, the dashboard, and both sample agents.
3. Document how to connect an agent on a second machine (NATS URL and credentials) in `README.md`.
4. Update `STATUS.md`.

## Outputs
- `examples/`, `docker-compose.yml`, `README.md` quick start.

## Check
`docker compose up` starts everything; restarting one sample agent's container leaves the other agent's running task unaffected, and the restarted agent shows `online` again on the dashboard.
