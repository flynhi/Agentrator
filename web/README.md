# Agentrator dashboard

React 18 + Vite + Tailwind 4 + zustand + TanStack Query.

- `npm install && npm run build`: the hub then serves it at `http://HUB:8787/ui/` (or set `AGENTRATOR_WEB_DIR`).
- `npm run dev`: dev server on :5173, talking to the hub on :8787. Point elsewhere with `?hub=http://host:8787`; set a token with `localStorage.setItem("agentrator.token", "...")`.

Views: **Agents** (sidebar by project with live status, overview, agent detail with tasks, activity, commands and a composer), **Projects** (every provider's sessions per project and machine), **Fleet** (multi-select to send a task, pause or resume, or form a team). Keys: `1` `2` `3` switch views, `Esc` back to overview, `Ctrl+Enter` sends. The bell turns on desktop alerts when an agent finishes, errors or needs you.

Third-party code: see [NOTICE](NOTICE).
