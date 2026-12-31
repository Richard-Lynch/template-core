# template-core's own targets. Same entrypoint as every generated repo (D63): `make` lists them,
# `make check` is the gate, and on the host every target runs in this repo's devcontainer.
# Host-only, like bridge.mk's: they act on GitHub as you (tags, issues) through git and gh.
HOST_TARGETS += release release-dry-run release-pr release-pr-dry-run full-run friction-triage \
	friction-triage-json fleet-status fleet-status-strict fleet-pins fleet-clean fleet-clean-apply test-plan test-plan-json
include make/bridge.mk

# Changelog fragments (D146): dk's, with Python at the root (`--layout flat`); see changelog.d/README.md.
release-pr: ## host: open or update the release PR from changelog.d/ (L8)
release-pr-dry-run: ## host: preview the release PR from changelog.d/ (L8)
release-pr release-pr-dry-run:
	@python3 tools/dev.py dk release pr --layout flat --lock "uv lock" $(if $(filter release-pr-dry-run,$@),--dry-run) $(ARGS)

full-run: ## host: start CI's full run on main's newest commit, and run every failed run on it again; `make release` needs them green (D156)
	@python3 -m tools.full_run start

release: ## host: tag a main whose full run is green and push the tag; comments the friction it fixes (L8, `dk release tag`): VERSION=vX.Y.Z
release-dry-run: ## host: preview the release and its checks (L8): VERSION=vX.Y.Z
release release-dry-run:
	$(if $(VERSION),,$(error VERSION is required, e.g. make release VERSION=v2.0.0))
	@python3 -m tools.full_run require
	@python3 tools/dev.py dk release tag $(VERSION) $(if $(filter release-dry-run,$@),--dry-run) $(ARGS)

fleet-status: ## host: fleet CI, open Renovate PRs and template versions (F2, F7)
fleet-status-strict: ## host: `make fleet-status`, but exit 1 unless every repo is green and current
fleet-status fleet-status-strict:
	@python3 -m tools.fleet status $(if $(filter fleet-status-strict,$@),--strict) $(ARGS)

fleet-pins: ## host: own repos called by a floating tag or branch in discovered fleet workflows (F6)
	@python3 -m tools.fleet pins $(ARGS)

fleet-clean: ## host: report merged branches, finished worktrees and orphaned containers; reports only (F9)
fleet-clean-apply: ## host: remove what `make fleet-clean` lists (F9)
fleet-clean fleet-clean-apply:
	@python3 -m tools.fleet clean $(if $(filter fleet-clean-apply,$@),--apply) $(ARGS)

friction-triage: ## host: open friction issues grouped by layer and path (L15)
friction-triage-json: ## host: `make friction-triage` as JSON (L15)
friction-triage friction-triage-json:
	@python3 -m tools.triage $(if $(filter friction-triage-json,$@),--json) $(ARGS)

test-plan test-plan-json: BASE ?= origin/main
test-plan: ## host: what this branch's changes have to run under the testing policy, and why (D152): [BASE=origin/main]
test-plan-json: ## host: `make test-plan` as JSON: [BASE=origin/main]
test-plan test-plan-json:
	@python3 tools/select_tests.py --base "$(BASE)" $(if $(filter test-plan-json,$@),--json) $(ARGS)

ifeq ($(IN_DEVCONTAINER),1)
.PHONY: setup check check-full fix lint types workflow-pins workflow-pins-check workflow-pins-check-all test test-selected test-full e2e audit dogfood render upgrade fragment fragments

setup: ## install dependencies and the git hooks (the devcontainer's postCreateCommand)
	uv sync --all-groups
	git config core.hooksPath .githooks
	@python3 tools/protect_venv.py

# CI's gate job runs this same `make check` (its name is a required check), so being in a GitHub job
# picks `make test-selected` there. `CI` doesn't: it can be set in anyone's devcontainer.
IN_GITHUB_JOB := $(shell python3 tests/kit/github_job.py)
STARTED := $(shell date +%s)
# CI shares the fast tests out over jobs (PARTS in tools/select_tests.py): the gate has part 1, and
# ci.yml's `tests-<n>` jobs set the others.
PART ?= $(if $(IN_GITHUB_JOB),1)
check: lint fragments workflow-pins-check types $(if $(IN_GITHUB_JOB),test-selected,test) ## the gate: lint, the changelog fragments, the release pins, types, `make test` (in CI `make test-selected`); no docker
	@python3 -m tools.ci_ran done check $(STARTED)

check-full: lint fragments workflow-pins-check-all types test-full ## the gate with `make test-full`: CI's nightly and pre-release run (heavy)
	uv run python -m tools.kept_workflows
	@python3 -m tools.ci_ran done check $(STARTED)

fix: ## format + autofix this repo's Python
	uv run ruff format
	uv run ruff check --fix

lint: ## prek hooks over every file git doesn't ignore, gitleaks over every commit, the Jinja sources, ast-grep rule tests
	python3 make/prek_lint.py
	gitleaks git --redact --no-banner
	uv run python tools/lint_jinja.py
	uv run ast-grep test --skip-snapshot-tests

types: ## pyrefly
	uv run pyrefly check

workflow-pins: ## write the commit of each release the template calls beside its tag, as its own repo has it (L17)
	uv run python -m tools.workflow_pins update

workflow-pins-check: ## each release the template calls has its commit; GitHub confirms every one main doesn't have (L17)
workflow-pins-check-all: ## `make workflow-pins-check`, but GitHub confirms them all (L17)
workflow-pins-check workflow-pins-check-all:
	@uv run python -m tools.workflow_pins $(if $(filter workflow-pins-check-all,$@),check-all,check)

test: ## fast tests on one option combination, everything on: render, lint, contracts; ARGS="-k ..."
	uv run pytest -m 'not e2e and not matrix and not update' $(ARGS)

test-selected: ## the fast tests on the combinations this commit needs, and the update tests, as CI's gate runs them (D156)
	uv run pytest -m 'not e2e' --combinations=selected $(if $(PART),--part=$(PART)) $(ARGS)

test-full: ## the fast tests on every tier's combinations, and the update tests (heavy); ARGS="-k ..." or ARGS=tests/test_update.py
	uv run pytest -m 'not e2e' --combinations=all $(if $(PART),--part=$(PART)) $(ARGS)

# One test at a time: each runs up to four containers. CI runs the same tests as parallel jobs, each
# on its own runner (.github/workflows/ci.yml, D154); without ARGS this is the serial way to run all.
e2e: ## render an app and a library and run their gates in their own devcontainers, as CI does: [ARGS=tests/test_e2e.py::test_web]
	uv run pytest --not-the-gate=e2e -m e2e -n 0 --basetemp=.e2e --durations=0 --durations-min=1 $(ARGS)

audit: ## known vulnerabilities in the locked dependencies (the reusable workflow's audit job)
	uv audit
	@python3 -m tools.ci_ran done audit $(STARTED)

dogfood: ## copy the files shared with generated repos from a fresh render; regenerate hello and the lifecycle docs; fetch the shared workflows at a new pin
	uv run python -m tools.dogfood

render: ## render a sample into .render/<name>: ARGS="kind=library has_docs=false"
	uv run python tools/render.py $(ARGS)

fragment: ## add this PR's changelog fragment to changelog.d/ (its README lists the types): TYPE=fixed TEXT="Fix the worker." [ARGS="--slug name"]
	$(if $(value TYPE),,$(error TYPE is required, e.g. make fragment TYPE=fixed TEXT="Fix the worker."))
	$(if $(value TEXT),,$(error TEXT is required, e.g. make fragment TYPE=fixed TEXT="Fix the worker."))
	dk release fragment --layout flat "$$FRAGMENT_TYPE" "$$FRAGMENT_TEXT" $(ARGS)
# Through the environment, verbatim, as generated repos' `make fragment` passes them.
fragment: export FRAGMENT_TYPE := $(value TYPE)
fragment: export FRAGMENT_TEXT := $(value TEXT)

# CI's gate job has the full history (fetch-depth: 0), gh and GH_TOKEN, which dk needs to find the PR.
# On a detached HEAD dk asks GitHub before it compares anything. Outside CI, a commit of origin/main
# with a clean tree has nothing to compare, so dk isn't run and no login is needed.
fragments: ## a shipped change needs a fragment (or the `no-changelog` label); version and CHANGELOG move only in release/*
	@if ! git rev-parse --quiet --verify origin/main > /dev/null; then \
		echo "fragments: no origin/main to compare with yet: not checked"; \
	elif [ -z "$${CI:-}" ] && git merge-base --is-ancestor HEAD origin/main && s=$$(git status --porcelain --untracked-files=all) && [ -z "$$s" ]; then \
		echo "fragments: ok, nothing here that isn't on origin/main"; \
	else dk release check-fragments --layout flat; fi

upgrade: ## upgrade this repo's dependencies inside the cooldown, then run the gate
	uv lock --upgrade
	$(MAKE) check
endif
