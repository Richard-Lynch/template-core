# template-core's own targets. Same entrypoint as every generated repo (D63): `make` lists them,
# `make check` is the gate, and on the host every target runs in this repo's devcontainer.
# Host-only, like bridge.mk's: they act on GitHub as you (tags, issues) through git and gh.
HOST_TARGETS += release friction-triage fleet-status fleet-pins fleet-clean
include make/bridge.mk

release: ## host: tag a green main and push the tag; comments the friction it fixes (L8, `dk release tag`): VERSION=vX.Y.Z [ARGS=--dry-run]
	$(if $(VERSION),,$(error VERSION is required, e.g. make release VERSION=v2.0.0))
	@python3 tools/dev.py dk release tag $(VERSION) $(ARGS)

fleet-status: ## host: every fleet repo (fleet.toml): main's CI, open Renovate PRs, template version vs the newest tag (F2, F7): [ARGS=--strict]
	@python3 tools/fleet.py status $(ARGS)

fleet-pins: ## host: own repos called by a floating tag or branch in any fleet workflow (F6)
	@python3 tools/fleet.py pins $(ARGS)

fleet-clean: ## host: merged branches, finished worktrees, containers of deleted checkouts on this machine (F9): [ARGS=--apply]
	@python3 tools/fleet.py clean $(ARGS)

friction-triage: ## host: open `friction` issues grouped by layer and path, with report counts (L15): [ARGS=--json]
	@python3 tools/triage.py $(ARGS)

ifeq ($(IN_DEVCONTAINER),1)
.PHONY: setup check fix lint types test e2e audit dogfood model render upgrade

setup: ## install dependencies and the git hooks (the devcontainer's postCreateCommand)
	uv sync --all-groups
	git config core.hooksPath .githooks

check: lint types test ## the gate: lint, types, fast template tests (no docker)

fix: ## format + autofix this repo's Python
	uv run ruff format
	uv run ruff check --fix

lint: ## prek hooks over every file, gitleaks over every commit, the Jinja sources, ast-grep rule tests
	prek run --all-files
	gitleaks git --redact --no-banner
	uv run python tools/lint_jinja.py
	uv run ast-grep test --skip-snapshot-tests

types: ## pyrefly
	uv run pyrefly check

test: ## fast tests: render every tier's combinations, lint them, contracts; ARGS="-k ..."
	uv run pytest -m 'not e2e' $(ARGS)

e2e: ## render an app and a library and run their gates in their own devcontainers, as CI does
	uv run pytest -m e2e -n 0 --basetemp=.e2e $(ARGS)

audit: ## known vulnerabilities in the locked dependencies (the reusable workflow's audit job)
	uv audit

dogfood: ## copy the files shared with generated repos from a fresh render; regenerate hello and the lifecycle docs
	uv run python -m tools.dogfood

model: ## export the entity model (tools/model) to docs/design/template-core/model/: JSON, schema, types, manifests
	uv run python -m tools.model

render: ## render a sample into .render/<name>: ARGS="kind=library has_docs=false"
	uv run python tools/render.py $(ARGS)

upgrade: ## upgrade this repo's dependencies inside the cooldown, then run the gate
	uv lock --upgrade
	$(MAKE) check
endif
