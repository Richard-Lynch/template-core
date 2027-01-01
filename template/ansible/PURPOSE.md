---
# managed by template-core
name: ansible
purpose: The ansible stack - an Ansible collection, its checks, its make targets and its release to Galaxy.
owner: template
committed: true
contents: [galaxy.yml, roles/, plugins/, tests/, extensions/, collection.py, collection_source.py, stack.mk, pyproject.toml]
---

# ansible

The ansible layer of template-core: one Ansible collection. Who owns what here:

- **template (owned, updated by `make update`):** `collection_source.py` (the install server), `stack.mk`, `collection.py` (what the make targets
  run), `pyproject.toml` (3-way merged: add your own tools to its `dev` group), `.gitignore`,
  `.python-version` (the Python of the editor's environment) and `pyrefly.toml` (what the editor's
  type checker reads).
- **seeded (yours from the first commit):** `galaxy.yml` (the collection's identity, **version** and
  dependencies), `meta/runtime.yml`, `.ansible-lint`, `README.md`, `CHANGELOG.md`, and the example
  role, filter, unit test and Molecule scenario under `roles/`, `plugins/`, `tests/` and `extensions/`.
- **project:** every other role, plugin and test, and anything you add.

`uv.lock` is created by `make setup` and committed, like `python/uv.lock`.
