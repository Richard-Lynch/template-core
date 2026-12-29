---
name: fleet-clean
description: Find and remove leftovers across the template fleet on this machine (merged branches, finished worktrees, containers and volumes of deleted checkouts). Use when the user asks to tidy up after work, free disk space, or after merging PRs.
user-invocable: true
disable-model-invocation: false
allowed-tools:
  - Bash(make fleet-clean)
---

# Clean up across the fleet (F9)

1. `make fleet-clean`: for every discovered fleet repo checked out under `~/code`, what is safe to
   remove: worktrees whose branch is merged (or gone upstream) and clean, local branches merged
   into its discovered default branch, and containers and volumes of checkouts that no longer
   exist. A checkout is considered only when the URL git fetches from identifies its GitHub owner
   and repository;
   a missing, unreadable or different origin is reported under `left alone` before any fetch.
2. Show the user the list. Anything dirty or unmerged is never touched; if it should go, the user
   decides by hand.
3. With their agreement, `make fleet-clean-apply` (it asks for approval: it deletes).
   Before deleting a worktree by hand, run `make clean` in it so its containers go too.
