"""The host bridge (make/bridge.mk): what `make <target>` on the host hands tools/dev.py.

Friction #17's regression test: quoted ARGS (and any variable) reach the devcontainer verbatim.
"""

import json
import subprocess
from pathlib import Path

import pytest

from tests.kit.docker import host_env
from tests.kit.render import render

STUB = """import json, sys
print(json.dumps(sys.argv[1:]))
"""


@pytest.fixture(scope="module")
def host_checkout(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A rendered repo whose tools/dev.py only reports the command it was asked to run."""
    out = render(tmp_path_factory.mktemp("bridge") / "demo-proj")
    (out / "tools" / "dev.py").write_text(STUB)
    return out


def on_host(out: Path, *argv: str) -> list[str]:
    result = subprocess.run(
        ["make", *argv], cwd=out, env=host_env(), capture_output=True, text=True, check=True
    )
    forwarded = json.loads(result.stdout)
    assert isinstance(forwarded, list)
    return forwarded


@pytest.mark.parametrize(
    "value",
    ["-k 'a and b'", 'x "double" y', "it's $0 $(rm -rf /) `id`", "--flag=a\\b"],
    ids=["single-quotes", "double-quotes", "dollar-and-backticks", "backslash"],
)
def test_variables_reach_the_devcontainer_verbatim(host_checkout: Path, value: str) -> None:
    assert on_host(host_checkout, "test", f"ARGS={value}") == [
        "run",
        "make",
        "test",
        f"ARGS={value}",
    ]


def test_every_forwarded_variable_is_passed(host_checkout: Path) -> None:
    forwarded = on_host(host_checkout, "module", "NAME=notes", "DESCRIPTION=Notes.", "MODULE=x")
    assert forwarded == ["run", "make", "module", "NAME=notes", "DESCRIPTION=Notes.", "MODULE=x"]


def test_host_targets_run_on_the_host(host_checkout: Path) -> None:
    assert on_host(host_checkout, "urls") == ["urls"]
    assert on_host(host_checkout) == ["run", "make", "help"]  # `make` alone


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ARGS", "tests/test_bridge.py -n 0"),
        ("MAKEFLAGS", r" -- ARGS=tests/test_bridge.py\ -n\ 0"),
        ("GNUMAKEFLAGS", "--dry-run"),
        ("PYTHON", "3.13"),
        ("VERSION", "v0.0.0"),
    ],
)
def test_the_make_running_these_tests_is_not_seen(
    host_checkout: Path, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    """`make test ARGS=...` leaves these to its children; each alone would change the answer
    (https://github.com/Richard-Lynch/template-core/issues/296)."""
    monkeypatch.setenv(name, value)
    assert on_host(host_checkout, "module", "NAME=x") == ["run", "make", "module", "NAME=x"]


def test_makefiles_the_caller_adds_are_not_read(
    host_checkout: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    extra = tmp_path / "extra.mk"
    extra.write_text("ARGS := extra\n")
    monkeypatch.setenv("MAKEFILES", str(extra))
    assert on_host(host_checkout, "test") == ["run", "make", "test"]


PROJECT_MK = """\
HOST_TARGETS += hello
.PHONY: hello
hello: ## host: say where it runs
	@echo '["hello", "on the host"]'

ifeq ($(IN_DEVCONTAINER),1)
.PHONY: seed
seed: ## load example data
	@echo seeding
endif
"""


def test_a_project_host_target_runs_on_the_host(tmp_path: Path) -> None:
    """project.mk comes before the bridge, so its HOST_TARGETS reach it (L5's `make release`)."""
    out = render(tmp_path / "demo-proj")
    (out / "tools" / "dev.py").write_text(STUB)
    (out / "project.mk").write_text(PROJECT_MK)
    assert on_host(out, "hello") == ["hello", "on the host"]
    assert on_host(out, "seed") == ["run", "make", "seed"]  # its devcontainer target is bridged


def test_project_mk_on_the_host_is_warning_free(tmp_path: Path) -> None:
    out = render(tmp_path / "demo-proj")
    (out / "tools" / "dev.py").write_text(STUB)
    (out / "project.mk").write_text(PROJECT_MK)
    result = subprocess.run(
        ["make", "seed"], cwd=out, env=host_env(), capture_output=True, text=True, check=True
    )
    assert "warning" not in result.stderr.lower(), result.stderr
