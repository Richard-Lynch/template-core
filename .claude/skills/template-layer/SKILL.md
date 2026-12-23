---
name: template-layer
description: Add a new layer (stack) to template-core or change an existing one, and prove it with the tiers and layer contracts. Use when working in template-core on template/<layer>/, layer.toml, a stack's questions, or a layer's lifecycles.
user-invocable: true
disable-model-invocation: false
allowed-tools:
  - Bash(make check:*)
  - Bash(make test:*)
  - Bash(make dogfood:*)
  - Bash(make render:*)
---

# Add or change a layer (L6)

A layer is a plain directory in `template/` that mirrors where it lands in a generated repo.

1. `template/<layer>/` holds `layer.toml` (name, owner, requires, axes, shared, root_owned),
   `copier.<layer>.yml` (its questions, `when: "{{ '<layer>' in stacks }}"`), `PURPOSE.md`,
   `layer.mk` (feeding the composites' `LAYER_*` lists; internal targets `<layer>-*`), `services.yaml` if it
   runs a service, and `lifecycles.toml` for any lifecycle it adds (the root `lifecycles.toml`
   header has the schema; a variant of a core lifecycle takes the next free letter, e.g. L9e).
2. `copier.yml`: `!include template/<layer>/copier.<layer>.yml`, its `_exclude` line
   (`/<layer>` when not in `stacks`), its seeds in `_skip_if_exists` and the reseed `_exclude`.
3. Its doc is `template/docs/template/<layer>.md` (`.jinja` if it reads the layer's answers;
   excluded in `copier.yml` when the layer is off): how to work in it, its targets and its rules
   for agents. Never add per-layer prose to the core's README.md, AGENTS.md or REPO.md: the
   generated index (`docs/template/README.md`, its line from the layer's `PURPOSE.md` `purpose`)
   links the doc (D150).
4. Anything it writes outside its directory (`docs/template/README.md` among them) goes in
   `layer.toml`'s `shared`; its skills live in `template/.claude/skills/template-*/` (owned) and
   are listed there too.
5. `make dogfood` (it regenerates the lifecycle docs, the layer docs index and the tiers' combinations), then `make check`:
   the contracts (ownership, shared paths, CODEOWNERS, docs, pins, lifecycles) run on it, with every option on. The other
   combinations its axes add run in CI's `make check`; run the ones it touches here first:
   `make test-full ARGS="-k <layer>"` (all of them is heavy).
6. `make e2e` before calling it done. Record the decision in DECISIONS.md.

`make render ARGS="stacks=[python,<layer>]"` renders a sample into `.render/` to look at.
