# ICM Workspace Forms

Use the form that matches the recurring unit of work. A workspace can combine forms, but only where that reflects real work.

| Form | Use it when | Basic shape |
|---|---|---|
| **Pipeline** | The same ordered steps produce a deliverable from new inputs each run. | `stages/01_.../`, `02_.../`; each stage has `CONTEXT.md`, inputs, output, and check. |
| **Record library** | Records such as people, clients, or sessions accumulate over time and need consistent retrieval. | `_templates/record/` and `records/<record>/`; each record follows the same shape and stores its own status. |
| **Knowledge bundle** | The deliverable is a navigable body of knowledge built from sources. | Keep raw sources, extraction process, and the curated linked knowledge product distinct. |
| **Context map** | The subject is an organization: teams, work, data, ownership, and relationships. | Typed node files link people/teams, jobs, processes, data, and governance. Use a schema only when it will be queried. |
| **System map** | The user needs to understand a codebase or other system and trace the effects of future edits. | Object and process descriptions link to an impact map; maintain it from evidence in the system. |

## Selection cues

- One outcome from repeated stages → Pipeline.
- Ongoing entities with a lifecycle → Record library.
- Ideas or evidence are the product → Knowledge bundle.
- Cross-team relationships are the product → Context map.
- A system's structure and change impact are the product → System map.

For a direct one-time task, use no form. For unfamiliar work, begin with the smallest plausible form and let real use show where it needs to grow.

## Building blocks

- **Sequence:** ordered work folders; one step's output becomes the next step's input.
- **Shelf:** a collection of same-shaped records or notes, often created from a template.
- **Catalog:** a small route or index that points to content without duplicating it.

Keep route files brief. Add a local `CONTEXT.md` router inside a reference library only when the collection is too large to scan easily. Prefer direct relative links that resolve. Use generated indexes only when there is a real need to query or navigate the collection.
