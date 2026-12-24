# managed by template-core: the core's targets. The root Makefile includes this file first, then
# every other */layer.mk; like each of them, it feeds the composites (`make setup`, `lint`, `check`)
# through the LAYER_* lists. Its leaf targets end in `-core`; the repo-wide verbs keep plain names.
ifeq ($(IN_DEVCONTAINER),1)
LAYER_SETUP += setup-core
LAYER_LINT += lint-core
LAYER_CHECK += check-core

.PHONY: setup-core lint-core docs-index drift update regenerate template-why add-stack remove-stack

# Whether ARGS picks some of a layer's tests, which can't reach the coverage floor:
# $(call subset,<the layer's test targets>,<words that pick tests>). Only if ARGS was typed on the
# command line, has one of those words, and every goal is `test` or one of those targets. Whatever
# else keeps the floor: `make check`, CI, `ARGS=-x`, ARGS from the environment or project.mk (on the
# host the bridge passes those on as if typed, so there `make python-test` takes them for a subset).
subset = $(and $(filter command,$(origin ARGS)),$(filter $(2),$(ARGS)),$(if $(filter-out test $(1),$(MAKECMDGOALS)),,yes))
SUBSET_NOTE = @echo "some tests only (ARGS): the coverage floor was not applied; \`make check\` applies it"

setup-core:
	git config core.hooksPath .githooks

# The core's prek hooks over every file git doesn't ignore, new ones included (each layer's prek
# project runs in its own lint).
lint-core:
	python3 make/prek_lint.py $(addprefix --skip ,$(LAYER_PREK))
	dk docs check

docs-index: ## rewrite REPO.md's index and required-checks table from every PURPOSE.md, MODULE.md and ruleset (`make lint` fails if stale)
	dk docs index

drift: ## fail if a newer template-core version exists (`make update` takes it)
	@copier check-update --quiet || { status=$$?; copier check-update; \
		echo "take it with \`make update\` (Renovate also opens it as a PR)"; exit $$status; }

# Each sub-make clears ARGS, or copier's arguments would reach pytest
# (https://github.com/Richard-Lynch/template-core/issues/189).
update: ## take a template-core version, refresh REPO.md's index, then the gate: [VERSION=v2.0.0] [ARGS="-d reseed=[python]"]
	copier update --defaults $(if $(VERSION),--vcs-ref $(VERSION)) $(ARGS)
	$(MAKE) setup ARGS=
	dk docs index
	$(MAKE) check ARGS=

regenerate: ## re-apply the template with the stored answers: owned files are the template's again, seeds and your code stay (clean tree only): [VERSION=v2.0.0]
	@git diff --quiet HEAD || { echo "regenerate: commit or stash your changes first" >&2; exit 1; }
	copier recopy --defaults --overwrite $(if $(VERSION),--vcs-ref $(VERSION))
	$(MAKE) setup ARGS=
	dk docs index
	$(MAKE) check ARGS=

template-why: ## is this path the template's? its owner (owned, seeded, example, project), layer, template version, local edits: FILE=Makefile
	$(if $(FILE),,$(error FILE is required, e.g. make template-why FILE=Makefile))
	dk template-why $(FILE)

add-stack: ## add a stack and its seeds (clean tree only); the next host `make` rebuilds: STACK=python
	dk stack add $(STACK)

remove-stack: ## remove a stack's directory and wiring (clean tree only): STACK=python
	dk stack remove $(STACK)
endif
