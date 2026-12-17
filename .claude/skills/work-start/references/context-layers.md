# ICM Context Layers

Use these layers to decide what the agent should read for a task. The structure limits context by routing the agent to the current step's contract, references, and working inputs instead of loading the entire workspace.

| Layer | Usual location | Job | Loading rule |
|---|---|---|---|
| **L0 — Identity** | Root `AGENTS.md` | Says what this workspace is and where work routes. | Always read on entry; keep it brief and stable. |
| **L1 — Workspace route** | Root `CONTEXT.md` | Maps task types or the overall workflow to folders. | Read on entry when the task needs routing. |
| **L2 — Step contract** | `CONTEXT.md` inside a working folder | Names exact inputs, process, outputs, and check. | Read for the active step only. |
| **L3 — Reference / factory** | `references/`, `_shared/`, schemas, style guides | Holds stable rules and knowledge reused across runs. | Load only items named by the active contract. |
| **L4 — Working artifacts / product** | `input/`, `output/`, run or record folders | Holds current sources, previous step output, drafts, and other run-specific material. | Load only files the active step uses. |

L0–L2 are the catalog and control surface; they route work rather than carry the full content. L3 is the factory configuration. L4 is the current material being processed or produced. Do not confuse reference material that constrains how to work with working artifacts that are the object of work.

## Contract minimum

For each active work step, its local `CONTEXT.md` should make these points findable:

- **Inputs:** exact relative paths, with each marked as per-run working input or stable reference.
- **Do not load:** unrelated stages, archived runs, or large libraries not needed here.
- **Process:** a small ordered set of actions; stop and report a missing required input.
- **Outputs:** exact paths and what each file should contain.
- **Check:** one observable pass condition; if it fails, do not advance dependent work.

If the files needed for one step become too large or difficult to reason about, narrow the input list, split the step, or route deeper into a reference collection. Do not solve context overload by loading everything and hoping the model finds the relevant parts.
