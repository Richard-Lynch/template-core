# managed by template-core: the ansible stack's targets. The root Makefile includes every */stack.mk;
# this one feeds the composites (`make setup`, `check`, `test`, `upgrade`). `make lint` stays the
# offline hooks: ansible-lint needs the collection's dependencies from Galaxy, so it is in the gate.
# Stack-internal targets are `ansible-*`; `ansible-check` is CI's ansible job.
# The collection is the directory with galaxy.yml: ansible/. A collection that still keeps
# galaxy.yml at the repo's root says so in project.mk: `ANSIBLE_COLLECTION := .`
ANSIBLE_COLLECTION ?= ansible
# With galaxy.yml at the root, the files of your own in tools/ that the collection ships, each by name:
# checked and built with the rest of it (docs/template/ansible.md, "A helper in tools/").
ANSIBLE_INCLUDE ?=
export ANSIBLE_INCLUDE
# The ansible-core versions `ansible-sanity` and `ansible-test` run on: one. A move to another adds
# it here for as long as the move takes (docs/template/ansible.md, "Moving to another ansible-core").
ANSIBLE_CORE_VERSIONS ?= 2.21
# What runs the scenarios in extensions/molecule/, laid over the locked tools like those versions.
ANSIBLE_MOLECULE ?= 26
# The Pythons of the hosts a collection's modules run on, besides the devcontainer's own: Debian 12
# (3.11), Ubuntu 24.04 (3.12), Debian 13 (3.13). The compile and import sanity tests and the unit
# tests run on each (docs/template/ansible.md, "The Pythons of the managed hosts").
ANSIBLE_PYTHONS ?= 3.11 3.12 3.13
# Part of `make editor`, on the host: the imports of the collection's own code, as `ansible-setup` has.
HOST_TARGETS += ansible-editor
.PHONY: ansible-editor
ansible-editor: editor-sync
	@ansible/.venv/bin/python ansible/collection.py $(abspath $(ANSIBLE_COLLECTION)) link
editor: ansible-editor

# Opt-in collection consumer. A private download is always a host operation.
HOST_TARGETS += ansible-prefetch ansible-refresh
.PHONY: ansible-prefetch ansible-refresh
ansible-refresh: ## host: refresh trusted main archives or a proposed lock with PR=<number>
	@test -f .github/workflows/ansible-read.yml || { echo 'Prepare the private registry reader first' >&2; exit 1; }
	@gh workflow run ansible-read.yml --ref main -f pr="$${PR:-}"

ANSIBLE_GATE_GOALS := ansible-check ansible-lint ansible-test ansible-sanity ansible-molecule test check update regenerate upgrade
ifneq ($(wildcard ansible/registry.url),)
ifneq ($(IN_DEVCONTAINER),1)
# Activation runs the new gate inside the update. Stage before entering the container.
ANSIBLE_REGISTRY_STATE := $(shell sed -n '2p' ansible/registry.url)
ifneq ($(ANSIBLE_REGISTRY_STATE),prepare)
$(filter-out update,$(ANSIBLE_GATE_GOALS)): ansible-prefetch
endif
# Read only the documented -d option. Never evaluate commands from ARGS here.
ANSIBLE_REGISTRY_OVERRIDE := $(lastword $(filter registry_ansible=%,$(value ARGS)))
ifeq ($(or $(ANSIBLE_REGISTRY_OVERRIDE),registry_ansible=$(ANSIBLE_REGISTRY_STATE)),registry_ansible=active)
update: ansible-prefetch
endif
endif
endif
ANSIBLE_PREFETCH_SOURCE := $(or $(ANSIBLE_LOCK_SOURCE),$(ANSIBLE_COLLECTION_SOURCE))
ansible-prefetch: ## host: verify locked Ansible originals before the gate
ifeq ($(wildcard ansible/registry.url),)
	@echo "Set registry_ansible=prepare before prefetch" >&2; exit 1
else ifeq ($(IN_DEVCONTAINER),1)
	@echo "Run ansible-prefetch on the host" >&2; exit 1
else ifeq ($(ANSIBLE_PREFETCH_SOURCE),galaxy)
	@echo 'Explicit public Galaxy selection'
else ifeq ($(ANSIBLE_PREFETCH_SOURCE),github)
	@python3 -I -B ansible/registry_fetch.py --offline --lock ansible/collections.lock.json --dest logs/registry-github
else ifeq ($(filter-out openartifact,$(ANSIBLE_PREFETCH_SOURCE)),)
	@python3 -I -B ansible/registry_fetch.py --op --lock ansible/collections.lock.json --dest logs/registry-openartifact --url "$$(tail -n 1 ansible/registry.url)"
else
	@echo "Unknown ANSIBLE_COLLECTION_SOURCE" >&2; exit 1
endif

# A collection recovery selection must never select a deploy stack's installer.
ifneq ($(origin ANSIBLE_LOCK_SOURCE),undefined)
$(foreach goal,$(ANSIBLE_GATE_GOALS),$(eval PRIVATE_ENV_FOR_$(goal) += ANSIBLE_LOCK_SOURCE))
endif

# Use the pipe even for the address. An isolated runner can have a private path.
ifneq ($(filter-out undefined,$(origin ANSIBLE_COLLECTION_SOURCE) $(origin OPENARTIFACT_ANSIBLE_URL) $(origin OPENARTIFACT_ANSIBLE_TOKEN)),)
$(foreach goal,$(ANSIBLE_GATE_GOALS),$(eval PRIVATE_ENV_FOR_$(goal) += ANSIBLE_COLLECTION_SOURCE OPENARTIFACT_ANSIBLE_URL OPENARTIFACT_ANSIBLE_TOKEN))
endif
ifeq ($(IN_DEVCONTAINER),1)
# Its own venv: /opt/venv is the python stack's. The editor sees it as ansible/.venv (compose.yaml).
ANSIBLE_UV := UV_PROJECT_ENVIRONMENT=$(patsubst %/venv,%/ansible-venv,$(UV_PROJECT_ENVIRONMENT)) uv --directory ansible
ANSIBLE_RUN = $(ANSIBLE_UV) run python collection.py $(abspath $(ANSIBLE_COLLECTION))
# The same on each ansible-core of the list, laid over the locked tools: $(call ANSIBLE_RUN_ON,<action>[,<uv options>])
ANSIBLE_RUN_ON = $(if $(strip $(ANSIBLE_CORE_VERSIONS)),,$(error ANSIBLE_CORE_VERSIONS is empty: nothing would be tested))set -e; for core in $(ANSIBLE_CORE_VERSIONS); do \
	$(ANSIBLE_UV) run --with "ansible-core==$$core.*" $(2) python collection.py $(abspath $(ANSIBLE_COLLECTION)) $(1) $(if $(strip $(ANSIBLE_PYTHONS)),--pythons $(ANSIBLE_PYTHONS),$(error ANSIBLE_PYTHONS is empty: the managed hosts' Pythons would not be tested)); done
STACK_SETUP += ansible-setup
STACK_CHECK += ansible-check
STACK_CHECK_CORE += ansible-disclose
STACK_TEST += ansible-test
STACK_UPGRADE += ansible-upgrade

.PHONY: ansible-setup ansible-check ansible-lint ansible-sanity ansible-test ansible-molecule ansible-build
.PHONY: ansible-gates ansible-disclose ansible-release-build
.PHONY: ansible-upgrade ansible-add ansible-release-status ansible-release-notes

ansible-setup: ## ansible: install its tools (creates/refreshes ansible/uv.lock; CI's UV_LOCKED=1 fails a stale one)
	$(ANSIBLE_UV) sync --all-groups
	$(ANSIBLE_RUN) link

ansible-check: ansible-lint ansible-gates ansible-sanity ansible-test ansible-molecule ansible-build ansible-release-notes ## ansible: the stack's gate (CI's ansible job)

ansible-lint: ## ansible: ansible-lint over the collection (.ansible-lint is yours)
	$(ANSIBLE_RUN) lint

ansible-gates: ## ansible: ansible-devkit's static checks of roles, plugins and molecule scenarios (devkit.toml is yours)
	$(ANSIBLE_RUN) gates

ansible-sanity: ## ansible: ansible-test sanity on each of ANSIBLE_CORE_VERSIONS, compile and import on ANSIBLE_PYTHONS too (tests/sanity/ignore-*.txt are yours)
	@$(call ANSIBLE_RUN_ON,sanity)

ansible-test: ## ansible: ansible-test units over tests/unit on each of ANSIBLE_CORE_VERSIONS and ANSIBLE_PYTHONS (nothing to run without it)
	@$(call ANSIBLE_RUN_ON,units)

ansible-molecule: ## ansible: every scenario in extensions/molecule/: converge, a second converge that changes nothing, verify (nothing to run without one)
	@$(call ANSIBLE_RUN_ON,molecule,--with "molecule==$(ANSIBLE_MOLECULE).*")

ansible-disclose: ## ansible: the disclosure gate over what this branch adds to main (in the core's gate: it reads commits)
	$(ANSIBLE_RUN) disclose

ansible-build: ## ansible: the collection's tarball and its SHA256SUMS into ansible/dist/, installed once to prove it
	$(ANSIBLE_RUN) build

ansible-release-build: ## ansible: `ansible-build` for a release: refuses files that differ from the commit
	$(ANSIBLE_RUN) build --committed

# What ansible-publish.yml asks: both print to stdout only (`make -s`). A repo that also releases
# another module passes its own tag prefix, so the two never share a tag.
ANSIBLE_TAG_PREFIX ?= v
ANSIBLE_PUBLISH ?=
ansible-release-status: ## ansible: galaxy.yml's identity and version, the release tag, and whether this commit releases it (needs GH_TOKEN, GITHUB_REPOSITORY, GITHUB_SHA)
	@python3 ansible/collection.py $(abspath $(ANSIBLE_COLLECTION)) status --tag-prefix $(ANSIBLE_TAG_PREFIX) --publish $(ANSIBLE_PUBLISH)

ansible-release-notes: ## ansible: the CHANGELOG.md section of galaxy.yml's version (in the gate: a version without one fails before it is merged)
	@python3 ansible/collection.py $(abspath $(ANSIBLE_COLLECTION)) notes

ansible-upgrade: ## ansible: upgrade its tools inside the cooldown
	$(ANSIBLE_UV) lock --upgrade

ansible-add: ## ansible: add a tool inside the cooldown: ARGS="--dev molecule"
	$(if $(ARGS),,$(error ARGS is required, e.g. make ansible-add ARGS="--dev molecule"))
	$(ANSIBLE_UV) add $(ARGS)
endif
