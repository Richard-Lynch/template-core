# Prior art

## The April 2026 attempt (`~/code/templates/`, local only, not in git)

**Shape.** `copier-base-python` was a meta-template that generated child templates
(`copier-python-library`, `copier-python-service`), which in turn generated projects. About 60% of the
content was shared through five modules (`core`, `github`, `pypi`, `docker`, `docs`): 43 Jinja partials,
pulled in with `{% include %}` and switched on by booleans. Updates were meant to cascade
base → child → project through `copier update`.

**Why it failed** (from its own audit, `docs/audit/06-architecture-maintainability.md`):

- **R1.** The base → child cascade never ran. The children had no answers file, and drift was already
  visible: `test-watch` was missing from the service template.
- **R2.** Three levels of Jinja (`{{ "{{" }} var {{ "}}" }}`, `.jinja.jinja`). One missing escape
  silently renders an empty string, and nothing linted for it.
- The children's `copier.yml` files were hand-copied and had diverged.
- **R3.** `template_type` conditionals sat inside shared partials, so every new type meant editing
  every partial.
- **R6.** `_tasks` ran `gh repo create --public` and pushed automatically.

**What it had that we lack.** These are now issues:

- Postgres and Redis + arq via docker-compose, `.env.example` (→ #15, #16)
- a multi-platform GHCR release (#17)
- gitleaks (#18)
- CODEOWNERS (#19)
- SECURITY.md and a license question (#20)
- commitizen (#21)
- ADRs (#22)
- pytest markers (#23)
- copier user defaults, shell aliases, and the `create-template`/`scaffold` skills (#24)

**Lesson taken (Q19).** Splitting the _template_ into templates is what hurts. template-core keeps one
template and makes the generated repo's layout the layering: each layer is a directory with an owner,
composed by each tool's native includes. There is no cascade, and no Jinja generating Jinja.

## ansible-devkit (Richard-Lynch/ansible-devkit)

Behaviour lives in a versioned package: the `devkit` CLI, released as git tags only, installed with
`uv tool install git+…@vX`, and configured per repo by `devkit.toml`. Alongside it sit a thin copier
template and three thin workflow callers pinned to a tag.

We follow this pattern (Q21) as `devkit-core` (#25). We avoid what didn't work there:

- a version as a copier _question_: answers are sticky (D22), so a new default never reaches existing
  repos;
- no answers file, which means no update stream;
- the same version written in two files.

## Other finds

- `standards` issue #32 (open): "a standards-compliant repo of type X … each type is a maintained
  template", with Python library, service and infrastructure as types.
- `IaaC/PROJECTS.md`: one line about Terraform. There is no earlier design for composing IaC modules.
