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

## Second reference
The owner said to combine omnigent's UI with another source that has not been named yet. Check `STATUS.md` open questions.
