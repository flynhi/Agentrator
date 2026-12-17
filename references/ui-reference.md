# UI reference: omnigent

Source: https://github.com/omnigent-ai/omnigent (folder `web/`). License: Apache 2.0.

## Stack to match
React 18, Vite, Tailwind CSS 4, zustand (client state), TanStack React Query (server state), shadcn-style components (`web/components.json`).

## What to adapt
- Overall layout: sidebar of agents grouped by project, main pane for the selected agent, bottom composer for commands.
- Status badges and host badges (see `web/src/components/HostBadge.tsx`, `AgentInfo.tsx`).
- Theme palette and dark mode approach (`web/scripts/generate-theme-palettes.mjs`).
- Keyboard shortcuts dialog pattern.

## License rules (Apache 2.0)
- Any copied or modified file keeps omnigent's copyright header and is listed in `web/NOTICE` with a note that it was modified.
- Ship omnigent's `LICENSE` text alongside copied code (`web/LICENSES/omnigent-LICENSE`).
- Do not use the Omnigent name, logo, or mascot. Agentrator has its own name and brand.

## Second reference: herdr (UX patterns, not code)
Source: https://github.com/herdrdev/herdr. License: Apache 2.0. It is a Rust terminal UI, so we borrow patterns rather than components:
- Sidebar that rolls agent state up to each project, so the project needing attention stands out.
- State badges `working`, `blocked`, `done`, `idle`, with a "done but unseen" marker per viewer.
- A combined agent list across machines, each machine reconnecting independently.
- Notification when an agent finishes or needs a decision.
- Keyboard-first navigation with full mouse support.
