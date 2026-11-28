# managed by template-python-app: the host entrypoint (D12, O15). `make <recipe>` runs `just <recipe>` in
# this checkout's devcontainer via tools/dev.py (started if needed), so the host needs only docker,
# python3 and the devcontainer CLI or npx. Inside the devcontainer it runs just directly.
# Host-only targets (they act on this checkout's container or on GitHub as you) are listed first.
# Every goal is phony, so a file named like a target can never shadow it (TRAP-0017).
.DEFAULT_GOAL := default
HOST_TARGETS := up down urls repo-check repo-apply
.PHONY: default $(HOST_TARGETS) $(filter-out $(HOST_TARGETS),$(MAKECMDGOALS))

up down urls:
	@python3 tools/dev.py $@
repo-check:
	@python3 tools/repo.py check
repo-apply:
	@python3 tools/repo.py apply

default $(filter-out $(HOST_TARGETS),$(MAKECMDGOALS)):
	@python3 tools/dev.py run just $(if $(filter default,$@),,$@) $(ARGS)
