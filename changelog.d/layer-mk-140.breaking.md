**Every layer has a `layer.mk`, and the composites' lists are `LAYER_*`**
(https://github.com/Richard-Lynch/template-core/issues/140, D149): `make update` replaces each
`<stack>/stack.mk` with `<stack>/layer.mk` and adds the core's `make/layer.mk`; the root `Makefile`
holds only the composites, the same in every repo. If your `project.mk` appends to a `STACK_*` list
(`STACK_CHECK += my-check`), rename it to `LAYER_*` (`LAYER_CHECK += my-check`) when you take this
release: make does not warn, and a target left on an old list silently drops out of the gate.
