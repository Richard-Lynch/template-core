How to add Renovate rules of your own is in `docs/template/core.md`, so every repo has it; until now it was
in the ansible stack's doc alone. A `renovate.json` that extends the template's `renovate.json5` comes
last and wins. One without that `extends` turns the template's config off: add it.
