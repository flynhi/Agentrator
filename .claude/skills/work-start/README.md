# Agent Architect

A portable, ICM-inspired workspace method and agent skill for starting work, structuring recurring workflows, and safely reorganizing existing projects.

## What is included

- SKILL.md: cross-agent work-start skill instructions.
- references/: workspace forms, context layers, Engelbart's augmentation lens, and source attribution.
- assets/templates/: starter files for workspace catalogs and stage contracts.

## Install

### Claude Code

Copy the contents of this repository into Claude Code's personal skills directory: ~/.claude/skills/work-start/ . Then invoke /work-start in Claude Code.

### Codex

Copy the skill folder to ~/.codex/skills/work-start/ and invoke it with $work-start.

### Other agents

Place the skill folder in the agent's documented skills or commands directory. If the host does not support slash commands, ask the agent to read SKILL.md before starting the task. Keep the skill folder accessible to every agent that should share its guidance.

Host-specific discovery conventions vary; check the agent's current documentation before choosing its install path.

## Use

Invoke /work-start (or the host's equivalent) to orient to a workspace, begin or resume work, or design a reusable folder system. The skill distinguishes one-off execution from building or restructuring a persistent workspace, and requires a reviewable migration proposal before moving or deleting existing files.

## Sources

This package draws on the Interpretable Context Methodology and Doug Engelbart's augmentation work. See references/sources.md for source links and attribution.
