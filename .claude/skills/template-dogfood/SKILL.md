---
name: template-dogfood
description: Change template-core's module template (template/python/scaffold/feature) or a file template-core shares with generated repos, then regenerate the derived files. Use when editing the scaffold, the hello example, tools/dev.py, make/bridge.mk, lifecycles.toml, or when test_repo or test_lifecycles says to run make dogfood.
user-invocable: true
disable-model-invocation: false
allowed-tools:
  - Bash(make dogfood:*)
  - Bash(make check:*)
  - Bash(make test:*)
---

# Change the module template and the derived files (L7)

`make dogfood` rewrites everything derived in template-core:

- the files shared with every generated repo (`tools/dogfood.py` names them), from a fresh render;
- the `hello` example, which is the module template rendered (never edit `modules/hello/` by hand);
- the lifecycle tables (README.md and `template/docs/template/lifecycles.md.jinja`) from
  `lifecycles.toml` and each layer's `lifecycles.toml`;
- the layer docs index (`template/docs/template/README.md.jinja`) from each layer's `PURPOSE.md`
  `purpose` line (D150).

1. Edit the source: `template/python/scaffold/feature/` (its own `[[ ]]` / `[% %]` dialect, `.tmpl`
   iff it uses Jinja), the shared file in `template/`, or a `lifecycles.toml`.
2. `make dogfood`, then `make check` (test_repo and test_lifecycles fail until the derived files match).
