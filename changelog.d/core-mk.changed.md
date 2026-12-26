The core's make targets (`setup-core`, `lint-core`, `update`, `drift`, `add-stack`, ...) are in
`make/core.mk`, no longer in the root `Makefile`, which now holds only the composites. The targets,
the `STACK_*` lists and `<stack>/stack.mk` keep their names, so a `project.mk` needs no change.
