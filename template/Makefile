# managed by template-core: `make` lists targets; `make check` is the gate (D63).
# This file holds only the composites, the same in every repo. Every layer's targets are in its own
# make file: the core's in make/layer.mk, each stack's or service's in <layer>/layer.mk, and a port's
# binding, rendered only while that port is on, in <layer>/<port>.mk beside it. Each feeds the
# composites through the per-verb lists LAYER_SETUP, LAYER_LINT, LAYER_CHECK, LAYER_FIX, LAYER_TEST,
# LAYER_AUDIT and LAYER_UPGRADE (not LINT etc.: make predefines some of those). A layer's
# LAYER_CHECK entry is its whole gate (`<layer>-check`, the core's `check-core`), which its CI caller
# runs (.github/workflows/<layer>.yml); a check that needs the full history (the python library's
# changelog fragments) goes in LAYER_CHECK_CORE, which the core's job runs with every commit fetched.
# A layer with its own prek project adds it to LAYER_PREK (`python/`), and the core's hooks skip it.
# This project's own targets go in project.mk (seeded; yours), never here. The layers' files and
# project.mk come before the bridge, so a `HOST_TARGETS += x` in them reaches it; each keeps its
# devcontainer targets inside `ifeq ($(IN_DEVCONTAINER),1)`.
LAYER_MK := make/layer.mk $(filter-out make/layer.mk,$(sort $(wildcard */layer.mk)))
include $(LAYER_MK)
include $(filter-out $(LAYER_MK) make/%,$(sort $(wildcard $(addsuffix *.mk,$(dir $(LAYER_MK))))))
-include project.mk
# template-core v3 renamed the STACK_* lists LAYER_* (#140): a target still fed to an old list
# would silently leave the gate, so a list set in a make file (project.mk, say) stops make.
$(foreach v,$(filter STACK_%,$(.VARIABLES)),$(if $(filter file override,$(origin $(v))),\
	$(error $(v) is LAYER_$(v:STACK_%=%) since template-core v3: rename it)))
include make/bridge.mk

ifeq ($(IN_DEVCONTAINER),1)
.PHONY: setup check check-core lint fix test audit upgrade

setup: $(LAYER_SETUP) ## install every layer's dependencies and the git hooks (postCreate)
	@:

check: $(LAYER_CHECK) ## the gate: everything CI checks (the core's and each layer's)
	@:

check-core: lint-core $(LAYER_CHECK_CORE) ## the core's gate (CI's core job, full history): its lint, the layers' history checks, then gitleaks over every commit
	gitleaks git --redact --no-banner

lint: $(LAYER_LINT) ## every prek hook over every file (each layer's too), then each layer's lint
	@:

fix: $(LAYER_FIX) ## format + autofix every layer
	@:

test: $(LAYER_TEST) ## every layer's tests; extra arguments: ARGS="-k hello -x"
	@:

audit: $(LAYER_AUDIT) ## known vulnerabilities in every layer's locked dependencies
	@:

# A recipe that runs the gate (or setup) clears ARGS: a command-line variable reaches every sub-make,
# so `make update ARGS="-d reseed=[python]"`'s copier arguments would become pytest's
# (https://github.com/Richard-Lynch/template-core/issues/189).
upgrade: $(LAYER_UPGRADE) ## upgrade every layer's dependencies inside the cooldown, then run the gate
	$(MAKE) check ARGS=
endif
