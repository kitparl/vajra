---
number: 0039
title: "AGENTS.md: other coding agents (Codex) follow CLAUDE.md"
type: decision
created: 2026-12-16
status: current
---

# AGENTS.md for Codex and other coding agents

## Why
Pranshu wants to hand some tasks to Codex as well as Claude Code. Codex reads `AGENTS.md`, not `CLAUDE.md`, so without it Codex would not know the project rules. Some rules also lived only in Claude Code's private memory, which other agents cannot see:
- no AI attribution trailer in commit messages
- smoke-run the real app after development
- always use the superpowers skills

## Decisions
- **`CLAUDE.md` stays the single rule set.** `AGENTS.md` tells the agent to read and follow `CLAUDE.md`, lists only its most important points as a reminder, and does not copy the rest. Project rules are changed only in `CLAUDE.md`.
- **The memory-only rules are written into `AGENTS.md`**, so every agent follows the same rules.
- The superpowers plugin is already enabled in Pranshu's Codex install, so the same skill workflow applies.
- **One agent per working tree at a time.** Finished work is committed before the next task goes to a different agent.
