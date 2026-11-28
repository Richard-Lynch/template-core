# Forwards every target to just (D12), exactly as generated projects do. `make test ARGS="-k x"` passes args.
# Goals are declared phony, so a file named like a target can never shadow it (TRAP-0017).
.DEFAULT_GOAL := default
.PHONY: default $(MAKECMDGOALS)
default $(MAKECMDGOALS):
	@just $@ $(ARGS)
