---
# Validated frontmatter (a flat YAML subset). `depends_on` is written by `make deps-sync` only.
name: common
summary: Generic ports and adapters every module may use (the clock, the HTTP client).
owner: project
status: active
depends_on: []
interfaces: []
---

# common

Shared code every module may import without declaring it. It stays generic: `common` imports no
other module (`make deps` checks it), so anything specific to one module belongs in that module.

- `ports/outbound.py`: `Clock`, the driven port for the current time (tests pass a fixed clock).
- `adapters/clock.py`: `SystemClock`, the real clock (UTC).
- `adapters/http.py`: `make_client`, the only way to build an outbound HTTP client (an explicit
  timeout and this app's User-Agent on every client; ast-grep checks the timeout).

Seeded by template-core: yours from the first commit, like any module.
