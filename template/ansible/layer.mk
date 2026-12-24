# managed by template-core: the ansible stack's targets. The root Makefile includes every */layer.mk;
# this one feeds the composites (`make setup`, `check`, `test`, `upgrade`). `make lint` stays the
# offline hooks: ansible-lint needs the collection's dependencies from Galaxy, so it is in the gate.
# Stack-internal targets are `ansible-*`; `ansible-check` is CI's ansible job.
# The collection is the directory with galaxy.yml: ansible/. A collection that still keeps
# galaxy.yml at the repo's root says so in project.mk: `ANSIBLE_COLLECTION := .`
ANSIBLE_COLLECTION ?= ansible
ifeq ($(IN_DEVCONTAINER),1)
# Its own venv: /opt/venv is the python stack's.
ANSIBLE_UV := UV_PROJECT_ENVIRONMENT=/tmp/ansible-venv uv --directory ansible
ANSIBLE_RUN = $(ANSIBLE_UV) run python collection.py $(abspath $(ANSIBLE_COLLECTION))
LAYER_SETUP += ansible-setup
LAYER_CHECK += ansible-check
LAYER_TEST += ansible-test
LAYER_UPGRADE += ansible-upgrade

.PHONY: ansible-setup ansible-check ansible-lint ansible-sanity ansible-test ansible-build
.PHONY: ansible-upgrade ansible-add ansible-release-status ansible-release-notes

ansible-setup: ## ansible: install its tools (creates/refreshes ansible/uv.lock; CI's UV_LOCKED=1 fails a stale one)
	$(ANSIBLE_UV) sync --all-groups

ansible-check: ansible-lint ansible-sanity ansible-test ansible-build ansible-release-notes ## ansible: the stack's gate (CI's ansible job)

ansible-lint: ## ansible: ansible-lint over the collection (.ansible-lint is yours)
	$(ANSIBLE_RUN) lint

ansible-sanity: ## ansible: ansible-test sanity (tests/sanity/ignore-*.txt are yours)
	$(ANSIBLE_RUN) sanity

ansible-test: ## ansible: ansible-test units over tests/unit (nothing to run without it)
	$(ANSIBLE_RUN) units

ansible-build: ## ansible: the Galaxy tarball and its sha256 into ansible/dist/
	$(ANSIBLE_RUN) build

# What ansible-release.yml asks: both print to stdout only (`make -s`). A repo that also releases
# another module passes its own tag prefix, so the two never share a tag.
ANSIBLE_TAG_PREFIX ?= v
ansible-release-status: ## ansible: galaxy.yml's identity and version, the release tag, and whether that release exists (needs GH_TOKEN, GITHUB_REPOSITORY)
	@python3 ansible/collection.py $(abspath $(ANSIBLE_COLLECTION)) status --tag-prefix $(ANSIBLE_TAG_PREFIX)

ansible-release-notes: ## ansible: the CHANGELOG.md section of galaxy.yml's version (in the gate: a version without one fails before it is merged)
	@python3 ansible/collection.py $(abspath $(ANSIBLE_COLLECTION)) notes

ansible-upgrade: ## ansible: upgrade its tools inside the cooldown
	$(ANSIBLE_UV) lock --upgrade

ansible-add: ## ansible: add a tool inside the cooldown: ARGS="--dev molecule"
	$(if $(ARGS),,$(error ARGS is required, e.g. make ansible-add ARGS="--dev molecule"))
	$(ANSIBLE_UV) add $(ARGS)
endif
