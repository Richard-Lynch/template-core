---
# managed by template-core
name: tools
purpose: The host bootstrap (dev.py) and the repo's own tooling, run through make.
owner: template
committed: true
contents: [dev.py, repo.py, make_help.py, deps.py, stack.py]
---

# tools

Stdlib Python scripts the template owns; `make` runs them (never call them directly). `dev.py`
bridges the host to this checkout's devcontainer; the rest move into devkit-core (`dk`) later.
