# managed by template-python-app: do not edit in project repos; add recipes to the justfile
set dotenv-load
set shell := ["bash", "-euo", "pipefail", "-c"]

# list recipes (`[default]`: the justfile's own recipes must not become the default)
[default]
default:
    @just --list --unsorted

# Locally this creates/refreshes uv.lock; CI sets UV_LOCKED=1, so a stale lock fails here instead.
# install dependencies and the git hooks (the devcontainer's postCreateCommand)
[group('setup')]
setup:
    uv sync --all-groups
    git config core.hooksPath .githooks

# what CI runs: install exactly what uv.lock pins, then the gate
[group('dev')]
ci:
    uv sync --locked --all-groups
    just check

# the gate: everything CI checks
[group('dev')]
check: lint types test check-extra

# format + autofix
[group('dev')]
fix:
    uv run ruff format
    uv run ruff check --fix

# every prek hook over every file, the ast-grep rule tests and deptry
[group('dev')]
lint:
    prek run --all-files
    uv run ast-grep test --skip-snapshot-tests
    uv run deptry src

[group('dev')]
types:
    uv run pyrefly check

# run tests; pass extra args, e.g. `just test -k hello -x`
[group('dev')]
test *args:
    uv run pytest {{ args }}

# run tests on another interpreter, in its own venv, e.g. `just test-on 3.13`
[group('dev')]
test-on python *args:
    UV_PROJECT_ENVIRONMENT=/tmp/venv-{{ python }} uv run --locked --all-groups --python {{ python }} pytest {{ args }}

# add dependencies (inside the cooldown), e.g. `make add ARGS=httpx2` or `just add --dev x`
[group('deps')]
add +packages:
    uv add {{ packages }}

[group('deps')]
audit:
    uv audit

# upgrade every dependency inside the cooldown, then run the gate
[group('deps')]
upgrade:
    uv lock --upgrade
    just check

# exit non-zero when a newer template-python-app version exists
[group('template')]
drift:
    copier check-update --quiet
