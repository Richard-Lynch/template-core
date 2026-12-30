---
# managed by template-core
name: deploy
purpose: The deploy stack - the Ansible that deploys, the units it deploys, and the deploy of every merge.
owner: template
committed: true
contents: [deploy.toml, playbooks/, apps/, inventory/, tests/, play.py, collection_source.py, cd.py, importable.py, runner/, ansible.cfg, stack.mk]
---

# deploy

The deploy layer of template-core: an Ansible repo that deploys. Who owns what here:

- **template (owned, updated by `make update`):** `collection_source.py` (the install server), `play.py` (runs a play), `cd.py` (what a change
  deploys, and how), `importable.py` (what may not lie around when they run), `runner/` (the deploy
  runner's own guard), `stack.mk`, `.gitignore`; `ansible.cfg` and `pyproject.toml` are 3-way merged, so
  you may add to them.
- **seeded (yours from the first commit):** `deploy.toml` (the units), `requirements.yml` (pinned
  collections), `known_hosts`, `.ansible-lint`, and the `hello` example in `playbooks/`, `apps/`,
  `inventory/` and `tests/`.

How a deploy runs, adding a unit, turning it on: [docs/template/deploy.md](../docs/template/deploy.md).
