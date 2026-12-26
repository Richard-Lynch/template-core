**Runner guardrails in every repo**, no longer only with the ansible or deploy stack (D148, https://github.com/Richard-Lynch/IaaC/issues/936):
`.github/workflows/runner-guards.yml` runs ansible-devkit's `devkit check workflow-fork-guard`
(FORKGUARD-01/02) and `devkit check lab-triggers` (LABTRIGGER-01) on every PR and push to main,
hosted and read-only, from ansible-devkit at the `ansible_devkit_ref` constant. It is not a
required check, and there is nothing to do on update. A repo whose own workflows select a
self-hosted runner gets findings to fix.
