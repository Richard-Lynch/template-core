"""`make friction-triage` (L15, tools/triage.py): open friction issues grouped by layer and path."""

from datetime import UTC, datetime

from tools import triage

NOW = datetime(2026, 12, 10, tzinfo=UTC)
BODY = """# make lint fails on a fresh app

## What happened
make lint: ...

## Paths
- `python/ruff.base.toml`
- python/stack.mk

## Repo
Richard-Lynch/app-x at v2.0.0
"""


def issue(number: int, body: str, comments: int = 0) -> dict[str, object]:
    return {
        "number": number,
        "title": f"friction {number}",
        "url": f"https://github.com/Richard-Lynch/template-core/issues/{number}",
        "body": body,
        "comments": [{}] * comments,
        "createdAt": "2026-12-01T00:00:00Z",
    }


def test_reads_the_paths_section() -> None:
    assert triage.paths(BODY) == ("python/ruff.base.toml", "python/stack.mk")
    assert triage.paths("## Paths\n<one owned or seeded path per line>\n") == ()
    assert triage.paths("no sections") == ()


def test_groups_reports_by_layer_and_path() -> None:
    reports = [
        triage.parse(issue(1, BODY, comments=2), NOW),
        triage.parse(issue(2, "## Paths\nmake/bridge.mk\n"), NOW),
        triage.parse(issue(3, "nothing structured"), NOW),
    ]
    assert [r.reports for r in reports] == [3, 1, 1]
    assert reports[0].age_days == 9
    groups = triage.grouped(reports)
    assert {layer: sorted(paths) for layer, paths in groups.items()} == {
        "python": ["python/ruff.base.toml", "python/stack.mk"],
        "core": ["(no path)", "make/bridge.mk"],
    }
    text = triage.render(reports)
    assert "3 open friction issues" in text
    assert "#1 (3 reports, 9d) friction 1" in text
    assert triage.render([]) == "no open friction issues"
