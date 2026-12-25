# The core (template-core)

<!-- managed by template-core: updated with the template; put your own notes elsewhere in docs/. -->

What every repo from template-core has, whatever its stacks. [lifecycles.md](lifecycles.md) maps each
operation to its `make` target.

## A second devcontainer

`make` and the git hooks use the devcontainer of `.devcontainer/devcontainer.json`, and take no other one
of the same folder for it. But don't put a second one in `.devcontainer/<name>/`: `.env` sets
`COMPOSE_PROJECT_NAME` for this checkout, and the devcontainer CLI prefers that to a compose file's own
`name:`. The second one joins this checkout's compose project, and `make down` or `make clean` removes it.

Give it a folder of its own, with a compose file there that has its own `name:`, and includes the root
one if it needs those services:

```text
<name>/.devcontainer/devcontainer.json   "dockerComposeFile": ["../compose.yaml"]
<name>/compose.yaml                      name: <repo>-<name>
                                         include: [../compose.yaml]
```

Start it with `devcontainer up --workspace-folder <name>`. Both then run side by side.
