---
name: fleet-workstreams
description: Run a large change across template-core and its tool repos as parallel workstreams (a coordinator, leads per issue, a shared brief, worktrees, PRs merged by the coordinator). Use when the user wants to split a lift or epic into parallel agents.
user-invocable: true
disable-model-invocation: true
allowed-tools:
  - Bash(make fleet-clean)
  - Bash(make fleet-status:*)
---

# Parallel workstreams (F8)

The owner's process for a lift (as run for template-core v2, #12):

1. **Brief:** one shared brief file for every lead: what to read first, the owner's style rules
   (make only, config in config files, Python scripts, no copier tasks, warning-free), the working
   rules (a worktree per branch, foreground long commands, never `--no-verify`), and "done" (gate
   green, PR open, CI green, not merged).
2. **Split:** one lead per issue, in priority order; a lead may run its own sub-agents with a full
   brief each. Cross-repo needs go to that repo's lead, never edited directly.
3. **Worktrees:** `git worktree add ~/code/<repo>-<topic> -b <branch> origin/main`; never the main
   checkout or another lead's worktree.
4. **Merge:** only the coordinator merges; leads rebase on main after each merge and renumber
   DECISIONS rows on collision.
5. **Clean up as you go:** after each merge, the lead deletes its branch and worktree and runs
   `make clean` in it first; `make fleet-clean` shows what is left on the machine. The
   `fleet-clean` skill handles removal with the user's approval. `make fleet-status` shows the fleet.
