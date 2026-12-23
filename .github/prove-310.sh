#!/usr/bin/env bash
# Temporary: see measure-310.yml.
set -eu
if [ "$WITH" = xdist-3.8 ]; then uv pip install --python /opt/venv/bin/python pytest-xdist==3.8.0; fi
uv run --no-sync python -c "import pytest, xdist; print('versions', pytest.__version__, xdist.__version__)"
uv run --no-sync pytest -n 0 tests/test_gate.py -k "one_worker or bracket" -v
