"""tools/lint_jinja.py: each check has a failing case and a near miss (PHIL-004)."""

from pathlib import Path

import pytest

from tools.lint_jinja import lint

# A nested copier template in its own dialect, as scaffold/feature is (D64).
NESTED = {
    "m/copier.yml": (
        "_templates_suffix: .tmpl\n_envops:\n"
        '  block_start_string: "[%"\n  block_end_string: "%]"\n'
        '  variable_start_string: "[["\n  variable_end_string: "]]"\n'
        '  comment_start_string: "[#"\n  comment_end_string: "#]"\n'
    )
}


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
        ({**NESTED, "m/[[ name ]].py.tmpl": "x = [[ name ]\n"}, "[[ name ]].py.tmpl:1:"),
        ({**NESTED, "m/a.py.tmpl": "plain = 1\n"}, "drop the .tmpl suffix"),
        ({**NESTED, "m/a.py": "x = [[ name ]]\n"}, "add the .tmpl suffix"),
        ({**NESTED, "m/[% if x %]a.py": ""}, "bad Jinja in path"),
    ],
    ids=[
        "syntax",
        "path-syntax",
        "needless-suffix",
        "missing-suffix",
        "nested-syntax",
        "nested-needless-suffix",
        "nested-missing-suffix",
        "nested-path-syntax",
    ],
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
        {"make/bridge.mk": "test:\n\tpytest $(ARGS)\n"},
        {"{% if x %}lib.mk{% endif %}": "build:\n\tuv build\n"},
        {**NESTED, "m/[[ name ]]/a.py.tmpl": "x = [[ name ]]\n", "m/b.py": "plain = 1\n"},
        {"py/copier.py.yml": 'q:\n  when: "{{ x }}"\n', "py/layer.toml": 'name = "{{"\n'},
    ],
    ids=[
        "valid-template",
        "valid-path",
        "plain-file",
        "make-variables",
        "conditional-plain-file",
        "valid-nested-template",
        "layer-declarations",
    ],
)
def test_near_misses_are_clean(tmp_path: Path, files: dict[str, str]) -> None:
    assert lint(tree(tmp_path, files)) == []
