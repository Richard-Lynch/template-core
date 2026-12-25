# managed by template-core: the deploy stack's targets. The root Makefile includes every */stack.mk;
# this one feeds the aggregates (`make setup`, `check`, `test`, `upgrade`). Stack-internal targets are
# `deploy-*`; `deploy-check` is CI's deploy job.
# `play` and `deploy` reach real hosts. They run on the host: the devcontainer has neither the SSH key
# nor the 1Password token. PLAYBOOK, EXTRA, CHECK, UNIT and APPLY reach the scripts through the
# environment (make exports command-line variables), so no shell quotes them again.
HOST_TARGETS += play deploy
DEPLOY_HOST_PYTHON := uv run --quiet --locked --no-dev --project deploy python

play: ## host: run one play, logged: PLAYBOOK=deploy/playbooks/hello.yml [EXTRA='name=value'] [CHECK=1]
	@$(DEPLOY_HOST_PYTHON) deploy/play.py

deploy: ## host: preview a unit of deploy/deploy.toml; with APPLY=1 deploy it as a merge does (preview, apply, a second run without changes, proof): UNIT=hello-dev [APPLY=1]
	@$(DEPLOY_HOST_PYTHON) deploy/cd.py deploy

ifeq ($(IN_DEVCONTAINER),1)
# Its own venv: /opt/venv is the python stack's.
DEPLOY_UV := UV_PROJECT_ENVIRONMENT=/tmp/deploy-venv uv --directory deploy
STACK_SETUP += deploy-setup
STACK_CHECK += deploy-check
STACK_TEST += deploy-test
STACK_UPGRADE += deploy-upgrade

.PHONY: deploy-setup deploy-check deploy-units deploy-lint deploy-test deploy-plan deploy-upgrade deploy-add

deploy-setup: ## deploy: install its tools (creates/refreshes deploy/uv.lock; CI's UV_LOCKED=1 fails a stale one)
	$(DEPLOY_UV) sync --all-groups

deploy-check: deploy-units deploy-lint deploy-test ## deploy: the stack's gate (CI's deploy job)

deploy-units: ## deploy: check deploy.toml (files exist, every glob matches, every file belongs to a unit)
	$(DEPLOY_UV) run python cd.py check

deploy-lint: ## deploy: ansible-lint (its syntax check included) over what this branch changes and the plays that use it
	$(DEPLOY_UV) run python cd.py lint

deploy-test: ## deploy: the tests in deploy/tests
	$(DEPLOY_UV) run python -m unittest discover -s tests

deploy-plan: ## deploy: the units this branch affects, in the order a merge deploys them
	@$(DEPLOY_UV) run python cd.py plan

deploy-upgrade: ## deploy: upgrade its tools inside the cooldown
	$(DEPLOY_UV) lock --upgrade

deploy-add: ## deploy: add a Python package inside the cooldown: ARGS="jmespath" (a play's) or ARGS="--dev molecule" (a check's)
	$(if $(ARGS),,$(error ARGS is required, e.g. make deploy-add ARGS="jmespath"))
	$(DEPLOY_UV) add $(ARGS)
endif
