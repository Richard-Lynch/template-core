**pytest no longer stops with `ImportPathMismatchError` on an unchanged file**
(https://github.com/Richard-Lynch/template-core/issues/295): on Docker Desktop, when
memory is short, a run could fail before any test with the same path named twice. `pytest.toml` now
sets `--import-mode=importlib`, which doesn't make that comparison. The template's tests import as
before (`from tests.conftest import ...`). Only a test directory you added without an `__init__.py`
is affected: its tests can no longer import a helper beside them by bare name (`import helpers`).
Add the `__init__.py` and import it from `tests`.
