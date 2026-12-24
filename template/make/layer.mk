# managed by template-core: the core's targets. The root Makefile includes this file first, then
# every other */layer.mk; like each of them, it feeds the composites (`make setup`, `lint`, `check`)
# through the LAYER_* lists. Its leaf targets end in `-core`; the repo-wide verbs keep plain names.
ifeq ($(IN_DEVCONTAINER),1)
LAYER_SETUP += setup-core
LAYER_LINT += lint-core
LAYER_CHECK += check-core

.PHONY: setup-core lint-core hook docs-index drift update regenerate template-why add-stack remove-stack

setup-core:
	git config core.hooksPath .githooks

# The core's prek hooks over every file git doesn't ignore, new ones included (each layer's prek
# project runs in its own lint).
lint-core:
	python3 make/prek_lint.py $(addprefix --skip ,$(LAYER_PREK))
	dk docs check

hook: ## one step of a commit or push alone, over every file, as a failed push names it: NAME=python:pyrefly
	$(if $(value NAME),,$(error NAME is required, e.g. make hook NAME=python:pyrefly))
	python3 make/prek_lint.py --stage pre-push "$$HOOK_NAME"
hook: export HOOK_NAME := $(value NAME)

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
