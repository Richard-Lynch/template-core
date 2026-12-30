---
name: template-pins
description: Move the release of a shared repo the template calls (workflows-python, workflows-web, ansible-devkit) with the full commit it is at, verified at its own repo. Use when bumping a `<name>_ref` in a copier question file by hand, or when `make check` or a Renovate PR fails in `make workflow-pins-check`.
user-invocable: true
disable-model-invocation: false
allowed-tools:
  - Bash(make workflow-pins:*)
  - Bash(make workflow-pins-check:*)
  - Bash(make workflow-pins-check-all:*)
  - Bash(make dogfood:*)
  - Bash(git diff:*)
---

# Move the release of a shared repo (L17)

A release is two constants in `template/copier.core.yml` or `template/web/copier.web.yml`:
`<name>_ref`, the tag, and right below it `<name>_sha`, the full commit with the tag as its comment.
Renovate moves both. By hand:

1. Edit the tag in `<name>_ref` only. Never type a commit.
2. `make workflow-pins` fetches each tag from its trusted repo and writes the commits it is at; if one
   doesn't answer, has no such release or has it at no commit, or a file can't be written, no pin
   changes. Read the `git diff`.
3. `make dogfood`, which fetches the workflows at the new tag (D177).

`make workflow-pins-check` is in `make check`: it asks GitHub about each pair main doesn't have.
`make workflow-pins-check-all` asks about all of them, as a full run does. When it refuses:

- **not its trusted origin:** the `depName` isn't the repo `TRUSTED` in `tools/workflow_pins.py`
  names. A new shared repo is added there, in a reviewed PR.
- **not the commit of the release:** the commit was edited, or comes from a fork. Run
  `make workflow-pins`.
- **a release never moves:** its repo's tag is at another commit than main holds. Find out why there;
  take a new release, never the moved one.
- **called at something else than a pinned release:** a workflow in `template/` names one of our
  repos without its commit and release. Write `@{{ <name>_sha }} # {{ <name>_ref }}`.
- **cannot verify:** the message ends with git's reason. If GitHub didn't answer, keep the pins as
  they are and try again later. `couldn't find remote ref`: there is no such release.
  `expected commit type`: its tag is at no commit; take another release.
