# The core (template-core)

<!-- managed by template-core: updated with the template; put your own notes elsewhere in docs/. -->

Every repo from template-core has the core; each other layer (a stack such as python or web, a
service such as db) adds its own directory, make file and doc ([README.md](README.md) lists the
ones this repo has).

## What it is

| Area or file | What it holds |
| --- | --- |
| `Makefile`, `make/` | the composite targets and the bridge that runs every target in the devcontainer |
| `project.mk` | this project's own targets (yours) |
| `.devcontainer/`, `compose.yaml` | the dev image and this checkout's compose project |
| `.github/` | CI (`core.yml` and one caller per layer), rulesets, repository settings |
| `tools/dev.py` | the host bootstrap (`make` on the host calls it) |
| `REPO.md`, `*/PURPOSE.md` | the self-describing docs and their generated index |
| `docs/`, `data/`, `logs/` | your docs (bar `docs/template/`), local data, session output |

## Targets

The composites run the core's part and then every layer's: each layer's make file adds its own to
them, so the same command works in every repo.

| Target | Does |
| --- | --- |
| `make setup` | every layer's dependencies and the git hooks (the devcontainer runs it) |
| `make check` | the gate: everything CI checks |
| `make lint`, `make test`, `make fix` | each part of the gate, or the autofixes, over every layer |
| `make hook` | one step of a commit or push alone, over every file (`NAME=python:pyrefly`) |
| `make audit`, `make upgrade` | known vulnerabilities; dependency upgrades inside the cooldown |
| `make up`, `make down`, `make clean`, `make urls` | this checkout's containers, and the dev servers' addresses |
| `make update`, `make drift`, `make regenerate` | take a template release; are we behind; re-apply the answers |
| `make add-stack`, `make remove-stack` | add or remove a layer (`STACK=python`) |
| `make template-why`, `make friction` | whose is this file; report a template problem |
| `make docs-index` | refresh REPO.md's index and required-checks table |
| `make repo-check`, `make repo-apply` | compare or apply `.github/`'s repository settings |

In every layer the template owns, `make lint`, and so `make check`, takes every file git doesn't
ignore, the ones you have not added yet too: no `git add` first. It never writes to git's index. A
hook that changes a new file fails and names it. In a layer of your own, lint with
`python3 make/prek_lint.py <directory>/`; `prek run --all-files` there takes tracked files only, and `make lint` warns while the layer has new
ones. Files that only your own global gitignore covers count as new, since the devcontainer
doesn't see it: list them in `.gitignore`. Two checks look at staged files only, so for a new file
they first run at the commit: its size, and gitleaks' search for secrets. The git hooks take the
files being committed or pushed. A hook that reads the whole tree (typos, the import rules, the type
checkers) sees new files as well.

A push runs every step of a commit again on the files being pushed, and each layer's type checker,
which a commit leaves out. When it fails, its last lines (on stderr) name each step that failed,
with the end of its output and the `make hook` command that repeats that step alone. The full report
is above them, on stdout.

The first `make` with a new dev image pin needs the network: `tools/dev.py` checks that the pinned
devkit-core commit is its release tag's, and stops if it isn't. It remembers a proven pin in
`~/.cache/template-core/devkit-verified`, for every checkout on the machine. `make down` and
`make clean` always work.

`make` alone lists every target, each layer's included. [lifecycles.md](lifecycles.md) maps each
lifecycle to its target and skill.
