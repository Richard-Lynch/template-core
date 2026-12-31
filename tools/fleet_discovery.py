"""Discover the fleet without persisting GitHub's repository names."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

# The repository lives here. Older consumers still record the personal source.
TEMPLATE = "code-is-magic/template-core"

QUERY = """query($owner: String!, $cursor: String) {
  repositoryOwner(login:$owner) {
    __typename ... on User { isViewer } ... on Organization { viewerCanAdminister }
    repositories(first:100,after:$cursor,ownerAffiliations:OWNER,
      orderBy:{field:NAME,direction:ASC}) {
      totalCount pageInfo { hasNextPage endCursor }
      nodes { databaseId name nameWithOwner isArchived isFork visibility
        defaultBranchRef { name target { oid } }
        object(expression:"HEAD:.copier-answers.yml") { ... on Blob { text isTruncated } } }
    }
  }
}"""


class CommandError(Exception):
    """A command failed, with a sanitized diagnostic."""


@dataclass(frozen=True)
class Repository:
    """A discovered fleet repository."""

    name: str
    role: str
    note: str = ""
    owner: str = "Richard-Lynch"
    default_branch: str | None = "main"
    template_version: str | None = None
    database_id: int | None = None
    visibility: str = ""
    tip_oid: str | None = None

    @property
    def slug(self) -> str:
        """Return the unambiguous GitHub name."""
        return f"{self.owner}/{self.name}"


@dataclass(frozen=True)
class Account:
    owner: str
    read: int
    repositories: tuple[Repository, ...]
    ids: frozenset[int]


def tool_names(root: Path, owners: tuple[str, ...]) -> set[str]:
    """Derive tool names from the template pins."""
    names: set[str] = set()
    for path in (root / "template").rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            for owner, name in re.findall(
                r"(?im)^[^\n]*#.*?renovate:.*?\bdepName=([\w.-]+)/([\w.-]+)", text
            ):
                if owner.lower() in {item.lower() for item in owners}:
                    names.add(name.lower())
    if not names:
        msg = "no tool names found in template Renovate comments"
        raise ValueError(msg)
    core = (root / "template/copier.core.yml").read_text()
    match = re.search(
        r"(?m)^renovate_repo:\s*\n(?:(?:[ \t]+[^\n]*|[ \t]*)\n)*?"
        r"[ \t]+default:[ \t]*['\"]?([\w.-]+)",
        core,
    )
    if not match:
        msg = "no renovate_repo default found in template/copier.core.yml"
        raise ValueError(msg)
    names.add(match[1].lower())
    return names


def typed[T](value: object, expected: type[T], field: str) -> T:
    """Validate a JSON value without accepting bool as an integer."""
    if type(value) is not expected:
        msg = f"invalid {field}"
        raise ValueError(msg)
    return value


def parse_repo(
    node: object,
    owner: str,
    names: set[str],
    template: str,
    on_template: Callable[[str | None], str | None],
) -> tuple[int, Repository | None]:
    """Validate one repository and classify its fleet role."""
    row: dict[str, object] = typed(node, dict, "repository")
    ident = typed(row.get("databaseId"), int, "databaseId")
    name = typed(row.get("name"), str, "name")
    slug = typed(row.get("nameWithOwner"), str, "nameWithOwner")
    archived = typed(row.get("isArchived"), bool, "isArchived")
    fork = typed(row.get("isFork"), bool, "isFork")
    visibility = typed(row.get("visibility"), str, "visibility")
    if not name or slug.lower() != f"{owner}/{name}".lower() or not visibility:
        msg = "invalid repository identity or visibility"
        raise ValueError(msg)
    if "defaultBranchRef" not in row or "object" not in row:
        msg = "missing repository fields"
        raise ValueError(msg)
    branch_value = row.get("defaultBranchRef")
    branch = None
    tip = None
    if branch_value is not None:
        branch_row: dict[str, object] = typed(branch_value, dict, "defaultBranchRef")
        branch = typed(branch_row.get("name"), str, "default branch")
        if not branch:
            msg = "invalid default branch"
            raise ValueError(msg)
        target: dict[str, object] = typed(branch_row.get("target"), dict, "branch target")
        tip = typed(target.get("oid"), str, "branch oid")
        if not re.fullmatch(r"[0-9a-fA-F]{40}", tip):
            msg = "invalid branch oid"
            raise ValueError(msg)
    blob = row.get("object")
    text = None
    if blob is not None:
        blob_row: dict[str, object] = typed(blob, dict, "answers")
        text = typed(blob_row.get("text"), str, "answers text")
        if typed(blob_row.get("isTruncated"), bool, "answers isTruncated"):
            msg = "truncated answers file"
            raise ValueError(msg)
    try:
        version = on_template(text)
    except ValueError as error:
        msg = f"{slug}: {error}"
        raise ValueError(msg) from error
    role = (
        "template"
        if slug.lower() == template.lower()
        else "tool"
        if name.lower() in names
        else "generated"
        if version is not None
        else ""
    )
    if archived or fork or not role:
        return ident, None
    return ident, Repository(
        name,
        role,
        owner=owner,
        default_branch=branch,
        template_version=version,
        database_id=ident,
        visibility=visibility,
        tip_oid=tip,
    )


@dataclass(frozen=True)
class Page:
    """One validated GraphQL page."""

    total: int
    nodes: list[object]
    more: bool
    end: str | None


def parse_page(raw: str, account: str) -> Page:
    """Validate page metadata before processing its repository nodes."""
    data: dict[str, object] = typed(json.loads(raw), dict, "response")
    if "errors" in data:
        msg = "GraphQL errors in response"
        raise ValueError(msg)
    payload: dict[str, object] = typed(data.get("data"), dict, "data")
    owner: dict[str, object] = typed(payload.get("repositoryOwner"), dict, "repositoryOwner")
    kind = typed(owner.get("__typename"), str, "account kind")
    field = {"User": "isViewer", "Organization": "viewerCanAdminister"}.get(kind)
    if field is None or owner.get(field) is not True:
        msg = f"{account}: cannot prove full account access"
        raise ValueError(msg)
    connection: dict[str, object] = typed(owner.get("repositories"), dict, "repositories")
    total = typed(connection.get("totalCount"), int, "totalCount")
    nodes: list[object] = typed(connection.get("nodes"), list, "nodes")
    page: dict[str, object] = typed(connection.get("pageInfo"), dict, "pageInfo")
    more = typed(page.get("hasNextPage"), bool, "hasNextPage")
    if "endCursor" not in page:
        msg = "missing cursor field"
        raise ValueError(msg)
    end_value = page["endCursor"]
    end = typed(end_value, str, "endCursor") if end_value is not None else None
    return Page(total, nodes, more, end)


def collect_repositories(
    nodes: list[object],
    identity: tuple[str, set[str], str],
    on_template: Callable[[str | None], str | None],
    collected: tuple[set[int], list[Repository]],
) -> None:
    """Add validated repositories, rejecting duplicate IDs across pages."""
    owner, names, template = identity
    ids, repos = collected
    for node in nodes:
        ident, repo = parse_repo(node, owner, names, template, on_template)
        if ident in ids:
            msg = "duplicate repository id"
            raise ValueError(msg)
        ids.add(ident)
        if repo:
            repos.append(repo)


def scan_account(
    owner: str,
    names: set[str],
    template: str,
    on_template: Callable[[str | None], str | None],
    out: Callable[[list[str]], str],
) -> Account:
    """Walk all pages and reject an incomplete or inconsistent inventory."""
    cursor = None
    seen_cursors: set[str] = set()
    ids: set[int] = set()
    repos: list[Repository] = []
    count = None
    while True:
        argv = ["gh", "api", "graphql", "-f", f"query={QUERY}", "-f", f"owner={owner}"]
        if cursor is not None:
            argv += ["-f", f"cursor={cursor}"]
        page = parse_page(out(argv), owner)
        if page.total < 0 or (count is not None and count != page.total):
            msg = "inconsistent totalCount"
            raise ValueError(msg)
        count = page.total
        collect_repositories(page.nodes, (owner, names, template), on_template, (ids, repos))
        if page.end and page.end in seen_cursors:
            msg = "repeated cursor"
            raise ValueError(msg)
        if not page.more:
            break
        if not page.end:
            msg = "missing or repeated cursor"
            raise ValueError(msg)
        seen_cursors.add(page.end)
        cursor = page.end
    if len(ids) != count:
        msg = f"repository count mismatch: read {len(ids)}, expected {count}"
        raise ValueError(msg)
    return Account(owner, len(ids), tuple(repos), frozenset(ids))


def discover(
    root: Path,
    owners: tuple[str, ...],
    template: str,
    on_template: Callable[[str | None], str | None],
    out: Callable[[list[str]], str],
) -> tuple[Account, ...]:
    """Discover both accounts only when each complete scan succeeds."""
    try:
        response = out(["gh", "api", "-i", "user"])
    except CommandError as error:
        msg = "cannot verify OAuth repo scope"
        raise ValueError(msg) from error
    parts = re.split(r"\r?\n\r?\n", response, maxsplit=1)
    if not parts[1:] or not parts[0].startswith("HTTP/"):
        msg = "cannot read OAuth repo scope headers"
        raise ValueError(msg)
    headers = parts[0].splitlines()
    scopes = [
        value.strip()
        for line in headers[1:]
        if ":" in line
        for name, value in [line.split(":", 1)]
        if name.strip().lower() == "x-oauth-scopes"
    ]
    if not scopes or "repo" not in {s.strip() for value in scopes for s in value.split(",")}:
        msg = "cannot prove OAuth repo scope"
        raise ValueError(msg)
    names = tool_names(root, owners)
    accounts = []
    all_ids: set[int] = set()
    for owner in owners:
        try:
            account = scan_account(owner, names, template, on_template, out)
        except (CommandError, ValueError, OSError) as error:
            msg = f"{owner}: {error}"
            raise ValueError(msg) from error
        if all_ids.intersection(account.ids):
            msg = f"{owner}: duplicate repository id across accounts"
            raise ValueError(msg)
        all_ids.update(account.ids)
        accounts.append(account)
    templates = [
        repo for account in accounts for repo in account.repositories if repo.role == "template"
    ]
    if len(templates) != 1:
        owner = template.split("/", maxsplit=1)[0]
        msg = f"{owner}: expected exactly one template, found {len(templates)}"
        raise ValueError(msg)
    return tuple(accounts)
