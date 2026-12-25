"""Stacks not built yet, and one that won't be.

Each declares only the ports it intends (exhaustiveness is for supported stacks), its kind, its
artifact and its build verb.
"""

from tools.model.abstract import Status
from tools.model.kinds import PackageKind
from tools.model.layers import Stack
from tools.model.operations import Verb, VerbClass, VerbRole
from tools.model.ports import Capability, Provider
from tools.model.runtime import Artifact

PLANNED = Status.PLANNED


def _stack(sid: str, title: str, language: str, summary: str, issue: int | None) -> Stack:
    return Stack(
        id=sid,
        title=title,
        summary=summary,
        status=PLANNED,
        issue=issue,
        language=language,
        toolchain="to design",
        directory=f"{sid}/",
    )


def _kind(
    stack: str, name: str, summary: str, release: str, offers: tuple[str, ...] = ()
) -> PackageKind:
    return PackageKind(
        id=f"{stack}.{name}",
        title=name,
        summary=summary,
        stack=stack,
        name=name,
        artifacts=(f"{stack}.build",),
        release=release,
        offers=offers,
        status=PLANNED,
    )


def _artifact(stack: str, summary: str, destination: str) -> Artifact:
    return Artifact(
        id=f"{stack}.build",
        title=f"{stack} build",
        summary=summary,
        stack=stack,
        destination=destination,
        status=PLANNED,
    )


def _app(stack: str, title: str, app: str) -> Capability:
    return Capability(
        id=f"{stack}.cap.{app}",
        title=f"{stack} offers {app}",
        summary=f"A native {title} app.",
        stack=stack,
        interface=app,
        status=PLANNED,
    )


def _rest(stack: str) -> Provider:
    """A client app uses rest through a client generated for its language."""
    return Provider(
        id=f"{stack}.prov.rest",
        title=f"{stack} uses rest",
        summary="A client generated from the committed OpenAPI.",
        stack=stack,
        interface="rest",
        backends=("rest-own", "rest-external"),
        status=PLANNED,
    )


IOS = _stack("ios", "iOS", "Swift", "An iOS client: offers ios-app, uses rest.", None)
ANDROID = _stack("android", "Android", "Kotlin", "An Android client: like iOS.", None)
ANSIBLE = _stack(
    "ansible",
    "ansible",
    "YAML (Ansible)",
    "Ansible roles for machine config (#45). Its ports are still to design.",
    45,
)
DEPLOY = _stack(
    "deploy",
    "deploy",
    "YAML (Ansible)",
    "An Ansible repo that deploys on every merge (#374). Its ports are still to design.",
    374,
)
WEB_NEXT = Stack(
    id="web-next",
    title="web-next",
    summary="Not a stack: server rendering becomes web_serving: ssr inside web (Q3); see #39.",
    status=Status.REFUSED,
    issue=39,
    language="TypeScript",
    toolchain="pnpm, Next.js",
    directory="web-next/",
)

STACKS = (IOS, ANDROID, ANSIBLE, DEPLOY, WEB_NEXT)

PACKAGE_KINDS = (
    _kind("ios", "app", "A native iOS app.", "TestFlight / App Store", ("ios-app",)),
    _kind("android", "app", "A native Android app.", "Play Store", ("android-app",)),
    _kind("ansible", "roles", "A collection of roles.", "git tag"),
    _kind("deploy", "units", "Units that deploy to real hosts.", "every merge to main"),
)

CAPABILITIES = (_app("ios", "iOS", "ios-app"), _app("android", "Android", "android-app"))
PROVIDERS = (_rest("ios"), _rest("android"))

ARTIFACTS = (
    _artifact("ios", "An app build.", "TestFlight"),
    _artifact("android", "An app bundle.", "Play Console"),
    _artifact("ansible", "An Ansible collection.", "git tag"),
    _artifact("deploy", "The units a merge touches, applied.", "the managed hosts"),
)

VERBS = tuple(
    Verb(
        id=f"{s}-build",
        title=f"{s}-build",
        summary=f"Build the {s} artifact (planned).",
        owner=f"{s}.build",
        cls=VerbClass.LAYER,
        role=VerbRole.BUILD,
        status=PLANNED,
    )
    for s in ("ios", "android", "ansible", "deploy")
)
