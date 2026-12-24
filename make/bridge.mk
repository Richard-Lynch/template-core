# managed by template-core: the one entrypoint's plumbing (D63). Every repo includes this file
# unchanged. `make <target>` is the only command people, Claude Code, CI, hooks and docs use:
# - host-only targets (HOST_TARGETS) run here: they act on this checkout's containers or on GitHub
#   as you; a layer adds its own with `HOST_TARGETS += ...` in its layer.mk;
# - every other target, run on the host, re-runs itself in this checkout's devcontainer
#   (tools/dev.py starts it if needed, and rebuilds it first if its config changed); inside the
#   devcontainer (IN_DEVCONTAINER=1) it runs directly. With IS_HEADLESS_HOOK=1 in the environment (a
#   caller that can't wait) it fails at once unless the devcontainer is up and current.
# Every goal is .PHONY, so a file named like a target can never shadow it (TRAP-0017); recipes are
# single tool or script invocations, the logic in devkit-core's `dk` (pinned in the dev image).
SHELL := /bin/bash
.SHELLFLAGS := -euo pipefail -c
MAKEFLAGS += --no-builtin-rules --no-print-directory
.DEFAULT_GOAL := help
HOST_TARGETS += bootstrap up down clean urls repo-check repo-apply friction

.PHONY: $(HOST_TARGETS)
bootstrap: ## host: a fresh copy to a GitHub repo with green CI (resumable): [ARGS=--local|--public]
	@python3 tools/dev.py bootstrap $(ARGS)
up: ## host: build/start this checkout's devcontainer
	@python3 tools/dev.py up
down: ## host: stop this checkout's containers (volumes are kept)
	@python3 tools/dev.py down
clean: ## host: remove all this checkout made in Docker (containers, volumes, images)
	@python3 tools/dev.py clean
urls: ## host: where the dev servers' Docker-assigned ports are (starts nothing: `make up` first)
	@python3 tools/dev.py urls
repo-check: ## host: compare GitHub settings with .github/ (needs admin gh, or an admin token in GH_TOKEN)
	@python3 tools/dev.py dk repo check
repo-apply: ## host: apply .github/ rulesets, settings, environments, Pages (needs admin gh, or an admin token in GH_TOKEN)
	@python3 tools/dev.py dk repo apply
friction: ## host: report a template problem on template-core from a draft (deduped): FILE=logs/friction-x.md [ARGS=--dry-run]
	$(if $(FILE),,$(error FILE is required: a draft, e.g. make friction FILE=logs/friction-x.md))
	@python3 tools/dev.py dk friction $(FILE) $(ARGS)

# For `make run`, on the host and inside: make expands the `$` in a variable that it exports, and one
# given on its command line is exported by default.
ifneq ($(filter run,$(MAKECMDGOALS)),)
unexport ARGS
endif

ifneq ($(IN_DEVCONTAINER),1)
# On the host: anything else (and `make` alone) runs in the devcontainer, variables passed along
# verbatim: unexpanded ($(value)), single-quoted for the shell, any ' inside it escaped.
FORWARD := $(or $(filter-out $(HOST_TARGETS),$(MAKECMDGOALS)),help)
FORWARD_VARS := ARGS PYTHON VERSION ALIAS NAME DESCRIPTION MODULE STACK MSG REV DB KIND WORKER FILE TYPE TEXT TYPED_GOALS
# Each goal runs in a make of its own, which has to know if it was not the only one typed, or was run
# by another make (the level, a number): make/layer.mk's FLOOR_OFF.
TYPED_GOALS := $(MAKECMDGOALS) $(filter-out 0,$(MAKELEVEL))
TYPED_GOALS := $(if $(word 2,$(TYPED_GOALS)),$(TYPED_GOALS))
Q := '
shell-quote = $(Q)$(subst $(Q),$(Q)\$(Q)$(Q),$(value $(1)))$(Q)
.PHONY: $(FORWARD)
$(FORWARD):
	@python3 tools/dev.py run make $@ $(foreach v,$(FORWARD_VARS),$(if $(value $(v)),$(v)=$(call shell-quote,$(v))))
else
.PHONY: help
help: ## list targets (`make` alone)
	@dk help $(MAKEFILE_LIST)

# ARGS is a command line for this recipe's shell, as typed: with $(value) make expands no `$` in it.
# It isn't passed on, and neither are make's flags: a make that the command starts would obey both.
# A project's own `run` wins without a warning: the recipe is a pattern's, which make takes only for a
# target that has none. It skips patterns for a .PHONY target, so FORCE does that job here.
run: ## run a command line in the devcontainer, from the repo's root: ARGS="python logs/x.py"
ifneq ($(filter run,$(MAKECMDGOALS)),)
.PHONY: FORCE
r%n: FORCE
	$(if $(value ARGS),,$(error ARGS is required, e.g. make run ARGS="python logs/x.py"))
	@unset MAKEFLAGS MFLAGS; $(value ARGS)
endif
endif
