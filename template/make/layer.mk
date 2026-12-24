# managed by template-core: the core's targets. The root Makefile includes this file first, then
# every other */layer.mk; like each of them, it feeds the composites (`make setup`, `lint`, `check`)
# through the LAYER_* lists. Its leaf targets end in `-core`; the repo-wide verbs keep plain names.

# For `make run`, here and on the host: make expands the `$` in a variable that it exports, and one
# given on its command line is exported by default.
ifneq ($(filter run,$(MAKECMDGOALS)),)
unexport ARGS
endif

ifeq ($(IN_DEVCONTAINER),1)
LAYER_SETUP += setup-core
LAYER_LINT += lint-core
LAYER_CHECK += check-core

.PHONY: run setup-core lint-core docs-index drift update regenerate template-why add-stack remove-stack

# With ARGS typed after a test target, and only test targets as goals, the coverage floor is not
# applied. Everything else keeps it: no ARGS, `make check`, a make run by another make, and ARGS from
# the environment or project.mk (but the host's bridge passes those on as if typed). TYPED_GOALS, the
# bridge's, can only add goals, and MAKELEVEL a number that is no target: neither turns the floor off.
FLOOR_OFF = $(and $(filter command,$(origin ARGS)),$(strip $(ARGS)),$(if $(filter-out test test-on $(LAYER_TEST),$(MAKECMDGOALS) $(TYPED_GOALS) $(filter-out 0,$(MAKELEVEL))),,yes))
FLOOR_NOTE = $(if $(FLOOR_OFF),@echo "ARGS was given: the coverage floor was not applied; \`make check\` applies it")

# ARGS is a command line for this recipe's shell, as typed: with $(value) make expands no `$` in it.
# It isn't passed on, and neither are make's flags: a make that the command starts would obey both.
run: ## run a command line in the devcontainer, from the repo's root (scratch scripts go in logs/): ARGS="python logs/x.py"
	$(if $(value ARGS),,$(error ARGS is required, e.g. make run ARGS="python logs/x.py"))
	@unset MAKEFLAGS MFLAGS; $(value ARGS)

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
