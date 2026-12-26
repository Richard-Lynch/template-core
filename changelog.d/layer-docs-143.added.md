**Per-layer docs with a generated index** (https://github.com/Richard-Lynch/template-core/issues/143,
D150): `docs/template/README.md` (owned) lists the layers this repo has (the core, and each stack
or service), each with a one-line summary and a link to its doc; `docs/template/core.md`, the
core's, now covers the whole core. Each layer's doc now opens with how to work in it and its rules for agents, which moved
out of the seeded README.md and AGENTS.md: a new repo's README.md and AGENTS.md describe only the
core and link the index, so they stay true after `make add-stack` or `make remove-stack`. Your
existing README.md and AGENTS.md are seeds and keep their text; to adopt the new shape, replace
their per-stack lines and sections with a link to `docs/template/README.md`.
