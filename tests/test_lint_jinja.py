"""tools/lint_jinja.py: each check has a failing case and a near miss (PHIL-004)."""

from pathlib import Path

import pytest

from tools.lint_jinja import lint


def tree(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / "template" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root / "template"


def test_the_real_template_is_clean() -> None:
    assert lint(Path(__file__).resolve().parents[1] / "template") == []


@pytest.mark.parametrize(
    ("files", "finding"),
    [
        ({"a.py.jinja": "x = {{ name }\n"}, "a.py.jinja:1:"),
        ({"{% if x %}a.py{% endif %": ""}, "bad Jinja in path"),
        ({"a.toml.jinja": "plain = 1\n"}, "uses no Jinja"),
        ({"a.yml": "name: {{ project_name }}\n"}, "Jinja syntax in a plain file"),
    ],
    ids=["syntax", "path-syntax", "needless-suffix", "missing-suffix"],
)
def test_findings(tmp_path: Path, files: dict[str, str], finding: str) -> None:
    (found,) = lint(tree(tmp_path, files))
    assert finding in found


@pytest.mark.parametrize(
    "files",
    [
        {"a.py.jinja": "x = {{ name }}\n"},
        {"{% if x %}a.py{% endif %}": "plain\n"},
        {"a.toml": "plain = 1\n"},
        {"just/shared.just": "test *args:\n    pytest {{ args }}\n"},
        {"{% if x %}lib.just{% endif %}": "build:\n    echo {{ x }}\n"},
    ],
    ids=["valid-template", "valid-path", "plain-file", "just-braces", "conditional-just"],
)
def test_near_misses_are_clean(tmp_path: Path, files: dict[str, str]) -> None:
    assert lint(tree(tmp_path, files)) == []
