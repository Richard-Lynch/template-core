**`make check` in a python repo is about a third faster**
(https://github.com/Richard-Lynch/template-core/issues/313): `make setup` compiles the
dependencies to bytecode as it installs them. That adds about 2 seconds to an install and saves
about 7 on every `make check` of the example app, since nothing else in the devcontainer keeps
bytecode. The bytecode is in the venv's volume, never in the checkout.
