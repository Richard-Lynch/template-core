---
name: fleet-adopt
description: Bring an existing repo that was not generated from template-core onto it (the app-generic-mcp path, #37), keeping its code and history. Use when the user wants an existing project to join the template fleet.
user-invocable: true
disable-model-invocation: true
allowed-tools:
  - Bash(make fleet-status:*)
---

# Adopt a repo onto template-core (F3)

A checklist; each step is a make target in the repo or a skill.

1. Agree the answers with the user (stacks, kind, interfaces) from what the repo is today.
2. Render a fresh repo beside it with the `new-repo` skill, `--local` (no GitHub repo).
3. Move the project's code into the generated layout (modules under
   `python/src/<package>/modules/`, docs under `docs/`), never into owned files; anything the
   template doesn't cover goes in `project.mk` or a config overlay.
4. `make check` green in the new tree; then replace the old repo's tree with it in one commit on a
   branch of the old repo (its history stays), and open a PR.
5. After merge, `make repo-apply` there, add the repo to `fleet.toml` (role generated) in
   template-core, and `make fleet-status` shows it `current`.
