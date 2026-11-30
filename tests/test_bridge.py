"""The host bridge (make/bridge.mk): what `make <target>` on the host hands tools/dev.py.

Friction #17's regression test: quoted ARGS (and any variable) reach the devcontainer verbatim.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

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
    env = {k: v for k, v in os.environ.items() if k != "IN_DEVCONTAINER"}
    result = subprocess.run(
        ["make", *argv], cwd=out, env=env, capture_output=True, text=True, check=True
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
