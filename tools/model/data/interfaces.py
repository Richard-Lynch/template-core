"""Every interface: what stacks provide (capabilities) and rely on (providers)."""

from tools.model.abstract import Status
from tools.model.contracts import Direction, Interface, InterfaceKind

P = frozenset({Direction.PROVIDE})
C = frozenset({Direction.CONSUME})
PC = frozenset({Direction.PROVIDE, Direction.CONSUME})

INTERFACES = (
    Interface(
        id="rest",
        title="REST API",
        summary="HTTP and JSON, described by a committed OpenAPI document.",
        kind=InterfaceKind.API,
        directions=PC,
        contract="OpenAPI 3.1",
    ),
    Interface(
        id="mcp",
        title="MCP server",
        summary="Tools for AI agents, described by committed tool schemas.",
        kind=InterfaceKind.API,
        directions=PC,
        contract="MCP tool schemas (JSON Schema)",
    ),
    Interface(
        id="cli",
        title="Command line",
        summary="A command a person or script runs.",
        kind=InterfaceKind.COMMAND,
        directions=P,
    ),
    Interface(
        id="web-app",
        title="Web app",
        summary="An app people use in a browser.",
        kind=InterfaceKind.CLIENT_APP,
        directions=P,
    ),
    Interface(
        id="ios-app",
        title="iOS app",
        summary="A native app on iPhone and iPad.",
        kind=InterfaceKind.CLIENT_APP,
        directions=P,
        status=Status.PLANNED,
    ),
    Interface(
        id="android-app",
        title="Android app",
        summary="A native Android app.",
        kind=InterfaceKind.CLIENT_APP,
        directions=P,
        status=Status.PLANNED,
    ),
    Interface(
        id="docs-site",
        title="Docs site",
        summary="Versioned documentation people read in a browser.",
        kind=InterfaceKind.CLIENT_APP,
        directions=P,
    ),
    Interface(
        id="db",
        title="SQL database",
        summary="Relational data in Postgres.",
        kind=InterfaceKind.DATA,
        directions=C,
        contract="SQL (Postgres), with migrations",
    ),
    Interface(
        id="datasets",
        title="Local datasets",
        summary="Files in the checkout's data/ area, queried with DuckDB and Polars.",
        kind=InterfaceKind.DATA,
        directions=C,
    ),
    Interface(
        id="storage",
        title="Object storage",
        summary="Files and blobs through the S3 API.",
        kind=InterfaceKind.DATA,
        directions=C,
        contract="S3 API",
        status=Status.NEW,
    ),
    Interface(
        id="queue",
        title="Job queue",
        summary="Work handed to a worker to run later.",
        kind=InterfaceKind.MESSAGING,
        directions=C,
    ),
    Interface(
        id="schedule",
        title="Schedules",
        summary="Work run on a timer.",
        kind=InterfaceKind.MESSAGING,
        directions=C,
        status=Status.NEW,
    ),
    Interface(
        id="email",
        title="Email",
        summary="Messages sent to people's inboxes.",
        kind=InterfaceKind.MESSAGING,
        directions=C,
        status=Status.PLANNED,
    ),
    Interface(
        id="payments",
        title="Payments",
        summary="Charging people money.",
        kind=InterfaceKind.COMMERCE,
        directions=C,
        status=Status.PLANNED,
    ),
)
