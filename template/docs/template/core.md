# The core (template-core)

<!-- managed by template-core: updated with the template; put your own notes elsewhere in docs/. -->

What every repo from template-core has, whatever its stacks. [lifecycles.md](lifecycles.md) maps each
operation to its `make` target.

## Make targets Claude Code must ask about

`.claude/settings.json` lets Claude Code run every `make` target without asking. If some of yours
change things outside the repo (a deploy, an organisation's settings, secrets), name them:

```sh
make update ARGS="-d ask_targets=[deploy,org-apply]"
```

The answer is kept in `.copier-answers.yml`; to change it, give the whole list again (`[]` for none).
Each name becomes [`permissions.ask` rules](https://code.claude.com/docs/en/permissions), which win over
the `make:*` that allows the rest. They catch `make deploy`, `make deploy ARGS=...` and the name
anywhere after `make` (`make check deploy`, `make -C dir deploy`), after `&&` or an `A=b` in front too.
Claude Code then asks in every mode, auto mode included; where nobody can answer, the call is refused.

The rules read the command's text, so they are a prompt for the usual forms and no security boundary.
They don't catch:

- another target that runs the named one: name that one too;
- a name that isn't written out as it is: `make "deploy"`, `make $TARGET`;
- make started by something else: `sh -c "make deploy"`, `uv run make deploy`, `/usr/bin/make deploy`,
  a script;
- the command that the recipe runs.

They also ask when the name is only a word in an argument (`make test ARGS="-k deploy -x"`). What must
never happen by mistake needs a guard of its own: a credential that isn't there, or a CI environment.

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

## The secret scan

gitleaks looks for secrets in what you commit (the hook) and in every commit (`make check-core`), with
its own rules. `gitleaks.base.toml` takes one shape out of its `generic-api-key` rule: a citation id, such
as `brannock1995-absorbed-ratio-hold10`. The rule would report one in any field called `key`.

- **A finding that is no secret:** put its fingerprint in `.gitleaksignore`, one a line
  (`gitleaks git --redact --verbose` in the devcontainer prints it).
- **Rules of your own:** a `.gitleaks.toml` at the root is used instead of the template's file, which the
  template never writes. Start it with the template's, or you lose the exception above:

  ```toml
  [extend]
  path = "gitleaks.base.toml"
  ```
