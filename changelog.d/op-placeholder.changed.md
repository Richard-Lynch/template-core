The placeholder for where 1Password keeps a secret is written `op://<vault>/<item>/<field>` in
`project.mk`, `make/bridge.mk`, `tools/dev.py` and `docs/template/core.md`, so a scanner for secret
references finds none in a generated repo (D188). Your own `project.mk` is seeded: change its
comment by hand if a disclosure gate reads the repo.
