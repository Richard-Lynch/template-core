# template-python-app's own recipes. Same shape as a generated project's: `just check` is the gate.
set dotenv-load
set shell := ["bash", "-euo", "pipefail", "-c"]

# list recipes
[default]
default:
    @just --list --unsorted

# install dependencies and the git hooks; the devcontainer's postCreateCommand (CI sets UV_LOCKED=1)
[group('setup')]
setup:
    uv sync --all-groups
    git config core.hooksPath .githooks

# the gate: lint, types, fast template tests (no docker)
[group('dev')]
check: lint types test

# format + autofix this repo's Python
[group('dev')]
fix:
    uv run ruff format
    uv run ruff check --fix

# every prek hook over every file, the Jinja sources, and the template's ast-grep rule tests.
# --config: without it prek's workspace mode also runs template/.pre-commit-config.yaml over raw Jinja.
[group('dev')]
lint:
    prek run --all-files --config .pre-commit-config.yaml
    uv run python tools/lint_jinja.py
    uv run ast-grep test --skip-snapshot-tests

[group('dev')]
types:
    uv run pyrefly check

# fast tests: render every answer combination and check the output (no docker)
[group('dev')]
test *args:
    uv run pytest -m 'not e2e' {{ args }}

# render an app and a library, build each one's devcontainer, and run its gate, smoke, matrix, build and
# docs as CI does. Runs here in the devcontainer (host docker daemon); renders under .e2e/ so nested bind
# mounts resolve on the host. Serial: parallel `devcontainer up` calls race on one temp file.
[group('dev')]
e2e *args:
    uv run pytest -m e2e -n 0 --basetemp=.e2e {{ args }}

# copy the files this repo shares with generated repos from a fresh render (D38)
[group('template')]
dogfood:
    uv run python tools/dogfood.py

# render a sample project into .render/<name> to look at, e.g. `just render kind=library`
[group('template')]
render *answers:
    uv run python tools/render.py {{ answers }}

# upgrade this repo's dependencies inside the cooldown, then run the gate
[group('deps')]
upgrade:
    uv lock --upgrade
    just check
