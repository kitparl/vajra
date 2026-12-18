# AGENTS.md — Rules for Codex (and any other coding agent) in this repo

## Single source of truth: CLAUDE.md
**Before doing anything in this repo, read `CLAUDE.md` in the repo root and follow every rule in it exactly.**
It applies to you even though its title says "Claude Code". Wherever it says "Claude" or "Claude Code", read it as "you, the coding agent".

Do not copy rules from `CLAUDE.md` into this file. Keep one rule set; change project rules only in `CLAUDE.md`.

Most important points (full text in `CLAUDE.md`):
- Never `git commit` or `git push`. Only suggest a commit message.
- Reply to Pranshu in Hinglish.
- Use the superpowers skills for every task (brainstorming, writing-plans, executing-plans / subagent-driven-development, test-driven-development, systematic-debugging, verification-before-completion, requesting-code-review). Where a skill conflicts with `CLAUDE.md`, `CLAUDE.md` wins.
- Do not create git worktrees unless Pranshu asks.
- When development is done, ask the release-doc question and follow `docs/releases/README.md`.
- Add new learnings to `docs/knowledge/` (numbered files plus Hinglish topic notes).
- Read `.secret_notes` (production VPS specs) before starting a development task.

## Extra rules not written in CLAUDE.md
These were given by Pranshu to Claude Code and stored in its private memory, which you cannot see. They apply to you too.

1. **No AI attribution in commit messages.** Never add `Co-Authored-By` or any Claude/Codex/AI trailer to a suggested commit message.
2. **Run the real app where the change needs it.** Tests passing is not enough. For changes that touch runtime wiring (services, endpoints, model bundles, Kafka, alerts, UI), smoke-run the local stack after tests pass (`scripts/compose.sh ... up -d --build --wait <service>`, PAPER mode, hit the real endpoints). Skip only for docs-only or pure library logic, and say so. In the final message, state clearly what was run for real and what was not.
3. **Superpowers always.** Run the superpowers skills on every task in this repo, not only large ones.

## Working with Claude Code on the same repo
- Plans and specs live in `docs/superpowers/` (git-ignored, local only). Execution ledgers live in `.superpowers/sdd/<plan-name>/progress.md`. Read them to see where earlier work stopped.
- Do not work in the same working tree at the same time as another agent. Pranshu should commit finished work before handing the next task to a different agent.
