"""web's `feature` module kind (D136): the hex layers it renders, and the lint that holds them.

`make module` renders it through devkit-core's `dk module new`: in a web-only repo web's layer.mk
asks for web's half alone, in a python app python's `make module` renders both halves. The
project's own gate (`make web-check`: its prek hooks, tsc, Vitest with coverage, the build) then
runs on the result.
"""

import re
from pathlib import Path

import pytest
from copier import run_copy

from tests.kit.gate import devcontainer_env, make, web_setup
from tests.kit.render import TEMPLATE, commit, git, render

SCAFFOLD = TEMPLATE / "template" / "web" / "scaffold" / "feature"
LAYERS = {"domain", "ports", "adapters", "ui", "test"}


def add_module(out: Path, name: str, *args: str) -> Path:
    """`make module NAME=name` in ``out``; the web module's directory."""
    make(out, "module", f"NAME={name}", *args)
    return out / "web" / "src" / "modules" / name


@pytest.fixture(scope="module")
def web(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A rendered web-only project with its dependencies installed, committed."""
    out = render(tmp_path_factory.mktemp("web") / "demo-proj", stacks=["web"])
    commit(out, "rendered")
    web_setup(out)
    commit(out, "lock")
    git(out, "tag", "rendered")
    return out


@pytest.fixture
def clean(web: Path) -> Path:
    """The project as rendered, again: whatever the last test wrote is gone (node_modules stays)."""
    git(web, "reset", "--quiet", "--hard", "rendered")
    git(web, "clean", "--quiet", "-d", "--force", "--exclude=node_modules")
    return web


# https://github.com/Richard-Lynch/template-core/issues/109: by default Vitest gives a test 5 s and
# Testing Library a wait 1 s, which a slow machine reaches.
SLOW = """\
import { render, screen } from '@testing-library/react';
import { useEffect, useState } from 'react';
import { expect, test } from 'vitest';

function Late() {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => {
      setReady(true);
    }, 1500);
    return () => {
      clearTimeout(timer);
    };
  }, []);
  return ready ? <p>ready</p> : null;
}

test('a slow machine has time', async ({ task }) => {
  expect(task.timeout).toBe(30_000);
  render(<Late />);
  expect(await screen.findByText('ready')).toBeVisible();
});
"""
# A project's own limits, in the files it owns, and a test that hangs.
OWN_LIMITS = "test: { testTimeout: 1234, setupFiles: ['src/test/own.ts'] }"
OWN_SETUP = """\
import { configure } from '@testing-library/react';

configure({ asyncUtilTimeout: 321 });
"""
HANGS = """\
import { getConfig } from '@testing-library/react';
import { expect, test } from 'vitest';

test('waits as long as the project says', () => {
  expect(getConfig().asyncUtilTimeout).toBe(321);
});

test('hangs', () => new Promise(() => undefined));
"""


@pytest.mark.xdist_group("web-module")
def test_a_module_has_the_hex_layers_and_passes_the_gate(clean: Path) -> None:
    module = add_module(clean, "probe_notes", "DESCRIPTION=Notes, probed.")
    assert {p.name for p in module.iterdir() if p.is_dir()} == LAYERS
    assert (module / "ports" / "ProbeNotesApi.ts").is_file()
    assert (module / "adapters" / "httpProbeNotesApi.ts").is_file()
    assert "'/api/probe_notes/echo'" in (module / "adapters" / "httpProbeNotesApi.ts").read_text()
    assert "title: 'Probe Notes'," in (module / "module.tsx").read_text()
    assert "// Notes, probed." in (module / "module.tsx").read_text()
    (clean / "web" / "src" / "slow.test.tsx").write_text(SLOW)
    make(clean, "web-check")  # App.tsx shows it with no registration; coverage holds
    make(clean, "module-remove", "NAME=probe_notes")
    assert not module.exists()


@pytest.mark.xdist_group("web-module")
def test_a_project_sets_its_own_limits_and_a_hanging_test_fails(clean: Path) -> None:
    config = clean / "web" / "vite.config.ts"
    shipped = config.read_text()
    assert "defineConfig({})" in shipped
    config.write_text(shipped.replace("defineConfig({})", f"defineConfig({{ {OWN_LIMITS} }})"))
    (clean / "web" / "src" / "test" / "own.ts").write_text(OWN_SETUP)
    (clean / "web" / "src" / "hangs.test.ts").write_text(HANGS)
    env = devcontainer_env(clean) | {"NO_COLOR": "1"}
    output = make(clean, "web-test", "ARGS=src/hangs.test.ts", check=False, env=env)
    assert "Test timed out in 1234ms" in output, output
    assert "1 failed | 1 passed" in output, output


FLAKY = """\
import { beforeEach, expect, test } from 'vitest';

let runs = 0;
let fresh = 0;
beforeEach(() => {
  fresh = 0;
});

test('flaky', () => {
  runs += 1;
  fresh += 1;
  expect(fresh).toBe(1);
  expect(runs).toBeLessThan(5);
});
"""


@pytest.mark.xdist_group("web-module")
def test_some_tests_alone_pass_without_the_coverage_floor(clean: Path) -> None:
    """D172. The floor holds for anything but a typed subset, and a name no test has fails."""
    env = devcontainer_env(clean) | {"NO_COLOR": "1"}
    (clean / "web" / "src" / "flaky.test.ts").write_text(FLAKY)

    def web_test(args: str) -> str:
        return make(clean, "web-test", f"ARGS={args}", check=False, env=env)

    subset = make(clean, "web-test", "ARGS=src/App.test.tsx", env=env)
    assert subset.rstrip().splitlines()[-1].startswith("some tests only"), subset
    held = make(clean, "web-test", check=False, env=env | {"ARGS": "src/App.test.tsx"})
    assert "does not meet global threshold" in held, held
    unmatched = web_test("src/App.test.tsx -t nosuchtest")
    assert "No test ran: -t /nosuchtest/" in unmatched, unmatched
    assert "Error 1" in unmatched, unmatched
    make(clean, "web-test", "ARGS=src/flaky.test.ts --repeats=3", env=env)
    repeated = web_test("src/flaky.test.ts --repeats=4")  # the fifth run fails
    assert "1 failed" in repeated, repeated
    assert "expected 5 to be less than 5" in repeated, repeated


def test_make_module_renders_both_halves_in_a_python_app(tmp_path: Path) -> None:
    """A full-stack feature: python's half (registered) and web's, which calls its route."""
    out = render(tmp_path / "demo-proj", stacks=["python", "web"], kind="app")
    commit(out, "rendered")
    web = add_module(out, "probe_notes")
    python = out / "python" / "src" / "demo_proj" / "modules" / "probe_notes"
    assert (python / "adapters" / "rest.py").is_file()
    assert (
        "build_probe_notes()," in (out / "python" / "src" / "demo_proj" / "registry.py").read_text()
    )
    assert "'/api/probe_notes/echo'" in (web / "adapters" / "httpProbeNotesApi.ts").read_text()
    make(out, "module-remove", "NAME=probe_notes")
    assert not python.exists()
    assert not web.exists()


ADAPTER = "export { httpProbeApi } from '../adapters/httpProbeApi.ts';"
FAKE = "export { fakeProbeApi } from '../test/fakeProbeApi.ts';"
UI = "export { ProbePage } from '../ui/ProbePage.tsx';"
OTHER = "export { Echo } from '../../other/domain/schemas.ts';"
REACT = "export { useState } from 'react';"


# ESLint's report: a file's path on its own line, then `line:column  error  message  rule` lines.
ESLINT_LINE = re.compile(r"^\s+(\d+):\d+\s+error\s.*\s(\S+)$")


def eslint_errors(output: str) -> dict[tuple[str, int], list[str]]:
    """The rules ESLint reports, by file (from web/) and line."""
    found: dict[tuple[str, int], list[str]] = {}
    path = ""
    for text in output.splitlines():
        if text.strip().startswith("/") and "/web/src/" in text:
            path = "src/" + text.strip().split("/web/src/")[-1]
        elif match := ESLINT_LINE.match(text):
            found.setdefault((path, int(match[1])), []).append(match[2])
    return found


BROKEN = [
    ("domain/schemas.ts", ADAPTER, "boundaries"),
    ("ports/ProbeApi.ts", UI, "boundaries"),
    ("ui/ProbePage.tsx", ADAPTER, "boundaries"),
    ("ui/ProbePage.tsx", FAKE, "boundaries"),
    ("ui/ProbePage.tsx", OTHER, "boundaries"),
    ("domain/schemas.ts", REACT, "no-restricted-imports"),
]


@pytest.mark.xdist_group("web-module")
def test_lint_holds_a_module_to_its_layers(clean: Path) -> None:
    """Near misses: an inner layer reaching out, the UI past its port, a fake outside a test,
    another module's internals, React in the domain.

    None is added to git: the gate lints new files too (D171).

    One lint finds them all: each run loads the whole typed program (~450 MB).
    """
    add_module(clean, "other")
    module = add_module(clean, "probe")
    want = []
    for path, line, rule in BROKEN:
        target = module / path
        text = target.read_text() + line + "\n"
        target.write_text(text)
        want.append((path, len(text.splitlines()), rule))
    output = make(clean, "web-lint", check=False)
    found = eslint_errors(output)
    for path, line, rule in want:
        rules = found.get((f"src/modules/probe/{path}", line), [])
        assert any(rule in r for r in rules), f"{path}:{line}: no {rule}\n{output[-4000:]}"


@pytest.mark.parametrize("name", ["Notes", "notes-x", "common", "test", "9lives"])
def test_a_bad_name_is_refused(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError, match="name"):
        run_copy(str(SCAFFOLD), tmp_path, data={"name": name}, defaults=True, quiet=True)
