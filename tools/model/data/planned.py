"""Planned stacks: declared now so the binding table is exhaustive; built later."""

from tools.model.abstract import Status
from tools.model.contracts import Direction
from tools.model.data.interfaces import INTERFACES
from tools.model.layers import Stack
from tools.model.operations import Verb, VerbClass
from tools.model.ports import Capability, Provider
from tools.model.runtime import Artifact, PackageKind

PLANNED = Status.PLANNED


def _rest(stack: str, summary: str) -> Provider:
    return Provider(
        id=f"{stack}.prov.rest",
        title="rest (client)",
        summary=summary,
        interface="rest",
        status=PLANNED,
    )


def _app(stack: str, interface: str, summary: str) -> Capability:
    return Capability(
        id=f"{stack}.cap.{interface}",
        title=interface,
        summary=summary,
        interface=interface,
        status=PLANNED,
    )


def _rest_of(
    provided: set[str], consumed: set[str], reason: str
) -> tuple[dict[str, str], dict[str, str]]:
    """Mark every interface not ported as n/a with one reason.

    Returns:
        The not_provided and not_consumed maps.
    """
    not_provided = {
        i.id: reason
        for i in INTERFACES
        if Direction.PROVIDE in i.directions and i.id not in provided
    }
    not_consumed = {
        i.id: reason
        for i in INTERFACES
        if Direction.CONSUME in i.directions and i.id not in consumed
    }
    return not_provided, not_consumed


def _client(stack: str, title: str, language: str, app: str, issue: int | None) -> Stack:
    np, nc = _rest_of({app}, {"rest"}, "a client app reaches everything else through an API")
    return Stack(
        id=stack,
        title=title,
        summary=f"A {title} client: provides {app}, relies on rest.",
        status=PLANNED,
        issue=issue,
        language=language,
        toolchain="to design",
        lockfile="to design",
        directory=f"{stack}/",
        declaration=f"{stack}/layer.toml",
        make_file=f"{stack}/layer.mk",
        docs_page=f"docs/template/{stack}.md",
        kinds=(f"{stack}.app",),
        capabilities=(_app(stack, app, f"A native {title} app."),),
        providers=(_rest(stack, "A client generated from the committed OpenAPI."),),
        not_provided=np,
        not_consumed=nc,
    )


IOS = _client("ios", "iOS", "Swift (SwiftUI)", "ios-app", None)
ANDROID = _client("android", "Android", "Kotlin", "android-app", None)

_np, _nc = _rest_of(
    {"web-app", "rest"}, {"rest", "db", "storage", "email"}, "not planned for server rendering"
)
WEB_NEXT = Stack(
    id="web-next",
    title="web-next",
    summary="Next.js with server rendering: pages, route handlers, server-side data (#39).",
    status=PLANNED,
    issue=39,
    language="TypeScript",
    toolchain="pnpm, Next.js",
    lockfile="web-next/pnpm-lock.yaml",
    directory="web-next/",
    declaration="web-next/layer.toml",
    make_file="web-next/layer.mk",
    docs_page="docs/template/web-next.md",
    kinds=("web-next.app",),
    capabilities=(
        _app("web-next", "web-app", "Server-rendered pages."),
        _app("web-next", "rest", "Route handlers."),
    ),
    providers=(
        _rest("web-next", "A generated client."),
        Provider(
            id="web-next.prov.db",
            title="db",
            summary="Server components query Postgres.",
            interface="db",
            status=PLANNED,
        ),
        Provider(
            id="web-next.prov.storage",
            title="storage",
            summary="Server-side uploads.",
            interface="storage",
            status=PLANNED,
        ),
        Provider(
            id="web-next.prov.email",
            title="email",
            summary="Server-side email.",
            interface="email",
            status=PLANNED,
        ),
    ),
    not_provided=_np,
    not_consumed=_nc,
)

_anp, _anc = _rest_of(set(), set(), "Ansible roles configure machines; the contract is to design")
ANSIBLE = Stack(
    id="ansible",
    title="ansible",
    summary="Ansible roles for machine config (#45). Its ports are still to design.",
    status=PLANNED,
    issue=45,
    language="YAML (Ansible)",
    toolchain="ansible-core, ansible-lint, molecule",
    lockfile="to design",
    directory="ansible/",
    declaration="ansible/layer.toml",
    make_file="ansible/layer.mk",
    docs_page="docs/template/ansible.md",
    kinds=("ansible.roles",),
    not_provided=_anp,
    not_consumed=_anc,
)

STACKS = (IOS, ANDROID, WEB_NEXT, ANSIBLE)


def _kind(stack: str, kind: str, summary: str, artifact: str, release: str) -> PackageKind:
    return PackageKind(
        id=f"{stack}.{kind}",
        title=kind,
        summary=summary,
        stack=stack,
        artifacts=(artifact,),
        release=release,
        status=PLANNED,
    )


def _artifact(stack: str, name: str, summary: str, destination: str) -> Artifact:
    return Artifact(
        id=f"{stack}.{name}",
        title=name,
        summary=summary,
        stack=stack,
        build=f"{stack}-build",
        destination=destination,
        status=PLANNED,
    )


PACKAGE_KINDS = (
    _kind("ios", "app", "A native iOS app.", "ios.build", "TestFlight / App Store"),
    _kind("android", "app", "A native Android app.", "android.build", "Play Store"),
    _kind("web-next", "app", "A server-rendered site.", "web-next.image", "images"),
    _kind("ansible", "roles", "A collection of roles.", "ansible.collection", "git tag"),
)
ARTIFACTS = (
    _artifact("ios", "build", "An app build.", "TestFlight"),
    _artifact("android", "build", "An app bundle.", "Play Console"),
    _artifact("web-next", "image", "A Node server image.", "GHCR"),
    _artifact("ansible", "collection", "An Ansible collection.", "git tag"),
)

VERBS = (
    *(
        Verb(
            id=f"{s}-build",
            title=f"{s}-build",
            summary=f"Build the {s} artifact (planned).",
            owner=s,
            cls=VerbClass.LAYER,
            status=PLANNED,
        )
        for s in ("ios", "android", "web-next", "ansible")
    ),
)

CAPABILITY_BINDINGS = ()
PROVIDER_BINDINGS = ()
BACKENDS = ()
FRONTENDS = ()
WORKLOADS = ()
DEV_SERVICES = ()
MODULE_LAYERS = ()
MODULE_KINDS = ()
MODULE_FLAGS = ()
EXAMPLES = ()
GATES = ()
LIFECYCLES = ()
LIFECYCLE_WORKFLOWS = ()
OUT_OF_BAND = ()
SKILLS = ()
