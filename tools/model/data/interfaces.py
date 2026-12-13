"""Every interface: what stacks offer (through capabilities) and use (through providers)."""

from tools.model.abstract import Status, owned
from tools.model.contracts import (
    Audience,
    Contract,
    Direction,
    Generator,
    Interface,
    InterfaceFamily,
)

OFFER = frozenset({Direction.OFFER})
USE = frozenset({Direction.USE})
BOTH = frozenset({Direction.OFFER, Direction.USE})
PERSON, AGENT, PROGRAM = (Audience.PERSON,), (Audience.AGENT,), (Audience.PROGRAM,)

REST = Contract(
    format="OpenAPI 3.1",
    generators=(
        Generator(
            language="TypeScript",
            tool="openapi-typescript + openapi-fetch + zod",
            parts=(owned("<s>/src/api/", "the generated client and zod schemas"),),
        ),
        Generator(
            language="Python",
            tool="openapi-python-client",
            parts=(owned("<s>/src/<package>/clients/", "a generated client per contract"),),
        ),
        Generator(language="Swift", tool="swift-openapi-generator"),
        Generator(language="Kotlin", tool="openapi-generator (kotlin)"),
    ),
    fake="a fake adapter in each module, typed by the generated client",
)

STORAGE = Contract(
    format="S3 API",
    generators=(
        Generator(
            language="Python",
            tool="boto3, wired by the template: settings, client, fake",
            parts=(owned("<s>/storage.mk", "storage targets"),),
        ),
    ),
    fake="an in-memory object store",
    stand_in="core.minio",
    env_vars=("S3_ENDPOINT", "S3_BUCKET", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY"),
)

INTERFACES = (
    Interface(
        id="rest",
        title="REST API",
        summary="HTTP and JSON, described by a committed OpenAPI document.",
        family=InterfaceFamily.API,
        directions=BOTH,
        audience=PROGRAM,
        contract=REST,
    ),
    Interface(
        id="mcp",
        title="MCP server",
        summary="Tools for AI agents, described by committed tool schemas.",
        family=InterfaceFamily.API,
        directions=OFFER,
        audience=AGENT,
        contract=Contract(format="MCP tool schemas (JSON Schema)"),
    ),
    Interface(
        id="package",
        title="Package",
        summary="An importable API with a declared public surface, released for others.",
        family=InterfaceFamily.LIBRARY,
        directions=OFFER,
        audience=PROGRAM,
        contract=Contract(format="the public API: `__all__`, checked for breaking changes"),
        since="v3",
    ),
    Interface(
        id="cli",
        title="Command line",
        summary="A command a person or script runs.",
        family=InterfaceFamily.COMMAND,
        directions=OFFER,
        audience=PERSON,
    ),
    Interface(
        id="web-app",
        title="Web app",
        summary="An app people use in a browser.",
        family=InterfaceFamily.CLIENT_APP,
        directions=OFFER,
        audience=PERSON,
    ),
    Interface(
        id="ios-app",
        title="iOS app",
        summary="A native app on iPhone and iPad.",
        family=InterfaceFamily.CLIENT_APP,
        directions=OFFER,
        audience=PERSON,
        status=Status.PLANNED,
    ),
    Interface(
        id="android-app",
        title="Android app",
        summary="A native Android app.",
        family=InterfaceFamily.CLIENT_APP,
        directions=OFFER,
        audience=PERSON,
        status=Status.PLANNED,
    ),
    Interface(
        id="docs-site",
        title="Docs site",
        summary="Versioned documentation people read in a browser.",
        family=InterfaceFamily.CLIENT_APP,
        directions=OFFER,
        audience=PERSON,
    ),
    Interface(
        id="sql",
        title="SQL database",
        summary="Relational data in Postgres.",
        family=InterfaceFamily.DATA,
        directions=USE,
        contract=Contract(format="SQL (Postgres), with migrations", env_vars=("DATABASE_URL",)),
    ),
    Interface(
        id="datasets",
        title="Local datasets",
        summary="Files in the checkout's data/ area, queried with DuckDB and Polars.",
        family=InterfaceFamily.DATA,
        directions=USE,
    ),
    Interface(
        id="storage",
        title="Object storage",
        summary="Files and blobs through the S3 API.",
        family=InterfaceFamily.DATA,
        directions=USE,
        contract=STORAGE,
        since="v3",
    ),
    Interface(
        id="queue",
        title="Job queue",
        summary="Work handed to a worker to run later.",
        family=InterfaceFamily.MESSAGING,
        directions=USE,
    ),
    Interface(
        id="schedule",
        title="Schedules",
        summary="Work run on a timer.",
        family=InterfaceFamily.MESSAGING,
        directions=USE,
        since="v3",
    ),
    Interface(
        id="email",
        title="Email",
        summary="Messages sent to people's inboxes.",
        family=InterfaceFamily.MESSAGING,
        directions=USE,
        status=Status.PLANNED,
    ),
    Interface(
        id="payments",
        title="Payments",
        summary="Charging people money.",
        family=InterfaceFamily.COMMERCE,
        directions=USE,
        status=Status.PLANNED,
    ),
)
