# template-python-app's own targets. Same entrypoint as every generated repo (D63): `make` lists
# them, `make check` is the gate, and on the host every target runs in this repo's devcontainer.
include make/bridge.mk

ifeq ($(IN_DEVCONTAINER),1)
.PHONY: setup check fix lint types test e2e audit dogfood render upgrade

setup: ## install dependencies and the git hooks (the devcontainer's postCreateCommand)
	uv sync --all-groups
	git config core.hooksPath .githooks

check: lint types test ## the gate: lint, types, fast template tests (no docker)

fix: ## format + autofix this repo's Python
	uv run ruff format
	uv run ruff check --fix

lint: ## prek hooks over every file, the Jinja sources, the template's ast-grep rule tests
	prek run --all-files --config .pre-commit-config.yaml
	uv run python tools/lint_jinja.py
	uv run ast-grep test --skip-snapshot-tests

types: ## pyrefly
	uv run pyrefly check

test: ## fast tests: render every answer combination and lint the output; ARGS="-k ..."
	uv run pytest -m 'not e2e' $(ARGS)

e2e: ## render an app and a library and run their gates in their own devcontainers, as CI does
	uv run pytest -m e2e -n 0 --basetemp=.e2e $(ARGS)

audit: ## known vulnerabilities in the locked dependencies (the reusable workflow's audit job)
	uv audit --preview-features audit-command # opted in: uv marks the command experimental

dogfood: ## copy the files shared with generated repos from a fresh render (D38)
	uv run python tools/dogfood.py

render: ## render a sample into .render/<name>: ARGS="kind=library has_docs=false"
	uv run python tools/render.py $(ARGS)

upgrade: ## upgrade this repo's dependencies inside the cooldown, then run the gate
	uv lock --upgrade
	$(MAKE) check
endif
