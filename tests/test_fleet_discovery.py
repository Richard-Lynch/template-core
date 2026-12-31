"""Offline discovery validates the complete GitHub inventory before reporting it."""

import json
from pathlib import Path

import pytest
import yaml

from tools import fleet
from tools import fleet_discovery as discovery


# ruff: ignore[too-many-arguments] fixtures express independent repository properties.
def node(
    ident: int,
    owner: str,
    name: str,
    *,
    source: str | None = None,
    archived: bool = False,
    fork: bool = False,
    branch: str | None = "trunk",
) -> dict:
    return {
        "databaseId": ident,
        "name": name,
        "nameWithOwner": f"{owner}/{name}",
        "isArchived": archived,
        "isFork": fork,
        "visibility": "PRIVATE",
        "defaultBranchRef": {"name": branch, "target": {"oid": "a" * 40}} if branch else None,
        "object": {"text": source, "isTruncated": False} if source is not None else None,
    }


def page(nodes: list[dict], total: int, more: bool = False, cursor: str | None = None) -> str:
    return json.dumps(
        {
            "data": {
                "repositoryOwner": {
                    "__typename": "User",
                    "isViewer": True,
                    "repositories": {
                        "totalCount": total,
                        "pageInfo": {"hasNextPage": more, "endCursor": cursor},
                        "nodes": nodes,
                    },
                }
            }
        }
    )


def source() -> str:
    return f"_src_path: gh:{fleet.TEMPLATE}\n_commit: v1.2.3\n"


def test_names_come_from_real_template() -> None:
    assert {
        "workflows-python",
        "workflows-web",
        "config-renovate",
        "devkit-core",
    } <= discovery.tool_names(fleet.ROOT, fleet.OWNERS)


def test_discovery_roles_pages_and_exclusions() -> None:
    b, a = fleet.OWNERS
    responses = iter(
        [
            page(
                [
                    node(1, a, "template-core"),
                    node(2, a, "invented-tool", source=source()),
                    node(3, a, "invented-generated", source=source()),
                ],
                6,
                True,
                "next",
            ),
            page(
                [
                    node(4, a, "invented-archived", source=source(), archived=True),
                    node(5, a, "invented-fork", source=source(), fork=True),
                    node(6, a, "invented-empty", branch=None),
                ],
                6,
            ),
            page(
                [
                    node(7, b, "invented-tool"),
                    node(8, b, "invented-app", source=source()),
                    node(
                        9, b, "invented-other", source="_src_path: gh:other/template\n_commit: v1\n"
                    ),
                ],
                3,
            ),
        ]
    )
    # Inject an invented pin while exercising the same page processing as production.
    accounts = tuple(
        discovery.scan_account(
            owner, {"invented-tool"}, fleet.TEMPLATE, fleet.on_template, lambda _: next(responses)
        )
        for owner in (a, b)
    )
    repos = [repo for account in accounts for repo in account.repositories]
    assert [(r.name, r.role) for r in repos] == [
        ("template-core", "template"),
        ("invented-tool", "tool"),
        ("invented-generated", "generated"),
        ("invented-tool", "tool"),
        ("invented-app", "generated"),
    ]
    assert repos[1].template_version == "v1.2.3"
    assert repos[3].template_version is None
    assert [account.read for account in accounts] == [6, 3]


@pytest.mark.parametrize(
    "kind",
    [
        "failed",
        "errors",
        "null-owner",
        "missing-cursor",
        "repeated-cursor",
        "wrong-type",
        "truncated",
        "too-few",
        "too-many",
        "duplicate",
        "no-template",
    ],
)
# ruff: ignore[complex-structure] this test exercises independent corruptions.
def test_incomplete_scan_fails_without_partial_output(
    kind: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    owner = fleet.OWNERS[0]
    repo = node(1, owner, "template-core")
    payload = json.loads(page([repo], 1))
    connection = payload["data"]["repositoryOwner"]["repositories"]
    repo = connection["nodes"][0]
    if kind == "errors":
        payload["errors"] = [{"message": "bad"}]
    if kind == "null-owner":
        payload["data"]["repositoryOwner"] = None
    if kind in {"missing-cursor", "repeated-cursor"}:
        connection["pageInfo"] = {
            "hasNextPage": True,
            "endCursor": "same" if kind == "repeated-cursor" else None,
        }
    if kind == "wrong-type":
        repo["databaseId"] = "1"
    if kind == "truncated":
        repo["object"] = {"text": source(), "isTruncated": True}
    if kind == "too-few":
        connection["totalCount"] = 2
    if kind == "too-many":
        connection["totalCount"] = 0
    if kind == "duplicate":
        connection["nodes"] = [repo, repo]
        connection["totalCount"] = 2
    if kind == "no-template":
        repo["name"] = "invented"
        repo["nameWithOwner"] = f"{owner}/invented"
    calls = 0

    def fake(argv: list[str]) -> str:
        nonlocal calls
        if argv == ["gh", "api", "-i", "user"]:
            return "HTTP/2 200\nx-oauth-scopes: repo\n\n{}"
        calls += 1
        if kind == "failed":
            msg = "failed"
            raise fleet.CommandError(msg)
        if kind == "repeated-cursor" and calls > 1:
            connection["nodes"] = []
        if kind == "no-template" and calls > 1:
            return page([], 0)
        return json.dumps(payload)

    monkeypatch.setattr(fleet, "out", fake)
    assert fleet.main(["status"]) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert (fleet.TEMPLATE.split("/")[0] if kind == "no-template" else owner) in output.err


@pytest.mark.parametrize("command", ["status", "pins"])
def test_actions_refuses_before_discovery(
    command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setattr(discovery, "discover", lambda *args: pytest.fail("discovery ran"))
    assert fleet.main([command]) == 1
    assert "private" in capsys.readouterr().err


def test_missing_template_pin_metadata(tmp_path: Path) -> None:
    (tmp_path / "template").mkdir()
    with pytest.raises(ValueError, match="no tool names"):
        discovery.tool_names(tmp_path, fleet.OWNERS)
    (tmp_path / "template" / "pin").write_text(f"# renovate: depName={fleet.OWNER}/invented\n")
    (tmp_path / "template" / "copier.core.yml").write_text("other: value\n")
    with pytest.raises(ValueError, match="renovate_repo"):
        discovery.tool_names(tmp_path, fleet.OWNERS)


def test_status_uses_discovered_branch_and_answers(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    other, owner = fleet.OWNERS
    first = node(1, owner, "template-core")
    second = node(2, owner, "invented-tool", source=source(), branch="develop")
    second["defaultBranchRef"]["target"]["oid"] = "b" * 40
    pages = {
        owner: page(
            [
                first,
                second,
            ],
            2,
        ),
        other: page([node(3, other, "invented-tool", branch=None)], 1),
    }
    monkeypatch.setattr(discovery, "tool_names", lambda *args: {"invented-tool"})
    calls: list[list[str]] = []

    def out(argv: list[str]) -> str:
        calls.append(argv)
        if argv == ["gh", "api", "-i", "user"]:
            return "HTTP/2 200\nX-OAuth-Scopes: repo\n\n{}"
        if argv[:3] == ["gh", "api", "graphql"]:
            assert "target { oid }" in " ".join(argv)
            return pages[
                next(arg.removeprefix("owner=") for arg in argv if arg.startswith("owner="))
            ]
        if "tags" in argv[2]:
            return "v2.0.0"
        if "actions/runs?" in argv[2] or "/workflows/ci.yml/runs?" in argv[2]:
            return json.dumps({"total_count": 0, "workflow_runs": []})
        return "[]"

    monkeypatch.setattr(fleet, "out", out)
    assert fleet.main(["status", "--strict"]) == 1
    output = capsys.readouterr().out
    assert "develop none" in output
    assert "behind: v1.2.3 -> v2.0.0" in output
    assert "no default branch none" in output
    run_calls = [call[2] for call in calls if "actions/runs?" in call[2]]
    assert any(
        "template-core/actions/runs?" in call and "head_sha=" + "a" * 40 in call
        for call in run_calls
    )
    assert any(
        "invented-tool/actions/runs?" in call and "head_sha=" + "b" * 40 in call
        for call in run_calls
    )
    assert not any(
        ".copier-answers.yml" in " ".join(call) for call in calls if "graphql" not in call
    )


def test_discovery_does_not_hide_programming_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(discovery, "tool_names", lambda *args: {"invented"})

    def broken(*args: object) -> str:
        if args[0] == ["gh", "api", "-i", "user"]:
            return "HTTP/2 200\nX-OAuth-Scopes: repo\n\n{}"
        msg = "programming error"
        raise TypeError(msg)

    with pytest.raises(TypeError, match="programming error"):
        discovery.discover(fleet.ROOT, fleet.OWNERS, fleet.TEMPLATE, fleet.on_template, broken)


@pytest.mark.parametrize(
    "headers", ["", "X-OAuth-Scopes: public_repo", "x-oauth-scopes: read:user"]
)
def test_discovery_requires_repo_scope(headers: str) -> None:
    calls: list[list[str]] = []

    def out(argv: list[str]) -> str:
        calls.append(argv)
        return f"HTTP/2 200\r\n{headers}\r\n\r\nsecret body"

    with pytest.raises(ValueError, match="repo scope") as error:
        discovery.discover(fleet.ROOT, fleet.OWNERS, fleet.TEMPLATE, fleet.on_template, out)
    assert "secret body" not in str(error.value)
    assert calls == [["gh", "api", "-i", "user"]]


@pytest.mark.parametrize(
    ("kind", "field"), [("User", "isViewer"), ("Organization", "viewerCanAdminister")]
)
def test_discovery_requires_account_authority(kind: str, field: str) -> None:
    payload = json.loads(page([], 0))
    payload["data"]["repositoryOwner"].update({"__typename": kind, field: False})
    with pytest.raises(ValueError, match=r"invented-account.*access"):
        discovery.parse_page(json.dumps(payload), "invented-account")


def test_membership_does_not_require_a_version() -> None:
    owner = fleet.OWNERS[0]
    for text in (
        f"_src_path: gh:{fleet.TEMPLATE} # source\n",
        f"_src_path: 'gh:{fleet.TEMPLATE}' # source\n_commit: ''\n",
    ):
        _, repo = discovery.parse_repo(
            node(1, owner, "invented-app", source=text),
            owner,
            set(),
            fleet.TEMPLATE,
            fleet.on_template,
        )
        assert repo is not None
        assert repo.role == "generated"
        assert repo.template_version == ""
        assert fleet.template_state(repo.template_version, "v1.0.0") == "version unknown"
    with pytest.raises(ValueError, match=r"invented-app.*_src_path"):
        discovery.parse_repo(
            node(
                1, owner, "invented-app", source=f"# {fleet.TEMPLATE}\n_src_path: 'unterminated\n"
            ),
            owner,
            set(),
            fleet.TEMPLATE,
            fleet.on_template,
        )
    assert fleet.on_template(f"# {fleet.TEMPLATE}\n_src_path: gh:other/template\n") is None


@pytest.mark.parametrize(
    "text",
    [
        '_src_path: "gh:Richard-Lynch/template\\u002dcore"\n',
        '_src_path: "gh:invented/template\\u002dcore"\n',
        '_src_path: "gh:invented/\\\n  template"\n',
        "_src_path: gh:invented/\n\n  template\n",
        "_src_path: &source gh:invented/template\n",
        "_src_path: |\n  gh:invented/template\n",
    ],
)
def test_unreadable_source_stops_discovery(text: str) -> None:
    owner = fleet.OWNERS[0]
    with pytest.raises(ValueError, match=r"invented-app.*_src_path"):
        discovery.parse_repo(
            node(1, owner, "invented-app", source=text),
            owner,
            set(),
            fleet.TEMPLATE,
            fleet.on_template,
        )


def test_missing_source_is_not_fleet() -> None:
    assert fleet.on_template("_commit: v1.0.0\n") is None
    assert fleet.on_template("_src_path: gh:invented/other\n") is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("_src_path: gh:invented/template # comment", "gh:invented/template"),
        ("'_src_path': '/invented/O''Brien #1/starter' # comment", "/invented/O'Brien #1/starter"),
        ('"_src_path": "gh:invented/template"', "gh:invented/template"),
        ("_src_path: /invented/name#part # comment", "/invented/name#part"),
        ("_commit: v1", None),
        ("_src_path: 'unterminated", ValueError),
        ('_src_path: "invented\\path"', ValueError),
        ("'_src_path' missing colon", ValueError),
        ("_src_path: gh:invented/\n  continuation", "gh:invented/ continuation"),
        (
            "_src_path_extra: other\n_src_path.more: other\n_src_path: gh:invented/a",
            "gh:invented/a",
        ),
        ("_src_path: !tag invented", ValueError),
        ("_src_path: [invented]", ValueError),
        ("_src_path: gh:invented/a\n_src_path: gh:invented/b", ValueError),
    ],
)
def test_source_scalar_forms(text: str, expected: object) -> None:
    if expected is ValueError:
        with pytest.raises(ValueError, match="_src_path"):
            fleet.source_path(text)
    else:
        assert fleet.source_path(text) == expected


@pytest.mark.parametrize("prefix", ["/invented/", "/invented/O'Brien #1/", "/invented/: "])
def test_source_wrapped_by_pyyaml(prefix: str) -> None:
    source = prefix + "long name " * 12 + "starter"
    text = yaml.safe_dump({"_src_path": source})
    assert "\n  " in text
    assert fleet.source_path(text) == source


def test_source_double_quoted_wrapped() -> None:
    assert fleet.source_path('_src_path: "/invented/long name\n  more names"') == (
        "/invented/long name more names"
    )


@pytest.mark.parametrize("owner", ["code-is-magic", "Richard-Lynch"])
def test_copier_sources_across_transfer(owner: str) -> None:
    for path in (f"gh:{owner}/template-core", f"https://github.com/{owner}/template-core.git"):
        assert fleet.on_template(f"_src_path: {path}\n_commit: v2.14.0\n") == "v2.14.0"
    assert fleet.on_template(f"_src_path: gh:other-{owner}/template-core\n") is None
