---
# managed by template-core
name: ansible-project
purpose: The ansible-project stack - the pinned tools, make targets and gate of this repo's Ansible project.
owner: template
committed: true
contents: [project.py, stack.mk, pyproject.toml]
---

# ansible-project

The ansible-project layer of template-core: what checks this repo's Ansible project. That project is in
the directory `ANSIBLE_PROJECT_ROOT` names in `stack.mk`. Who owns what:

- **template (owned, updated by `make update`):** everything here: `stack.mk`, `project.py` (what the
  make targets run) and `pyproject.toml` (3-way merged: add your own tools to its `dev` group).
- **project:** all of that directory: the site play, inventory, playbooks, roles, collection
  requirements and Molecule scenarios. The template writes an example there once, or nothing at all when
  the project was adopted, and no update touches it.

`uv.lock` is created by `make setup` and committed. How to work with it:
[docs/template/ansible-project.md](../docs/template/ansible-project.md).
