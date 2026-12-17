# 02_dashboard — web UI over the hub API

## Inputs
- Working (this run): hub API from stage 01 (`hub/`, its OpenAPI at `GET /openapi.json`)
- Reference (stable): `references/ui-reference.md`, `references/architecture.md` (agent states and commands only)

Do not load: `connector/` internals, `stages/03_end-to-end/`.

## Process
1. Read `references/ui-reference.md` (omnigent for components, herdr for UX patterns).
2. Scaffold `web/` with React 18, Vite, Tailwind 4, zustand, React Query, matching the omnigent stack.
3. Adapt omnigent layout and components per `ui-reference.md`, following its license rules.
4. Screens: agent sidebar grouped by project and host with live status; agent detail with task timeline; command composer (dispatch, pause, resume, restart); fleet view with broadcast commands; projects view combining every machine's providers and sessions (`GET /inventory/projects`), with team forming (`POST /teams`). Live updates from the `/events` WebSocket.
5. Update `STATUS.md`.

## Outputs
- `web/`: dashboard source, `NOTICE`, `LICENSES/omnigent-LICENSE`.

## Check
With the hub and two connector agents running, the owner can pause and resume an agent from the dashboard and see its status change within 2 seconds without reloading the page.
