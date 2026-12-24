**pytest no longer stops with `ImportPathMismatchError` on an unchanged file**
(https://github.com/Richard-Lynch/template-core/issues/295): on Docker Desktop, when
memory is short, a run could fail before any test with the same path named twice. `pytest.toml` now
sets `--import-mode=importlib`, which doesn't make that comparison. A test that imports a helper from
its own directory by bare name (`import helpers`) must now name its package
(`from tests.helpers import ...`), as the template's tests do.
