"""The real metadata: every interface, layer, port and operation template-core has or plans.

Each module holds one layer's members (or the shared interfaces, backends and catalog), each
member with its own parts. `build` collects every module's collections into the model.
"""

from types import ModuleType

from tools.model.data import backends, catalog, core, interfaces, planned, python, services, web
from tools.model.model import TemplateModel

SOURCES: tuple[ModuleType, ...] = (core, python, web, services, planned)


def _all(name: str) -> tuple[object, ...]:
    return sum((tuple(getattr(m, name, ())) for m in SOURCES), ())


def build() -> TemplateModel:
    """Assemble and check the whole model.

    Returns:
        The model, checked whole: unique ids, references, ports, exhaustiveness, overlaps.
    """
    return TemplateModel.model_validate(
        {
            "interfaces": interfaces.INTERFACES,
            "constants": _all("CONSTANTS"),
            "parameters": _all("PARAMETERS"),
            "core": (core.CORE,),
            "stacks": (python.STACK, web.STACK, *planned.STACKS),
            "services": services.SERVICES,
            "package_kinds": _all("PACKAGE_KINDS"),
            "capabilities": _all("CAPABILITIES"),
            "providers": _all("PROVIDERS"),
            "backends": backends.BACKENDS,
            "artifacts": _all("ARTIFACTS"),
            "workloads": _all("WORKLOADS"),
            "dev_services": _all("DEV_SERVICES"),
            "rings": _all("RINGS"),
            "scaffolds": _all("SCAFFOLDS"),
            "examples": _all("EXAMPLES"),
            "verbs": _all("VERBS"),
            "gates": _all("GATES"),
            "lifecycles": _all("LIFECYCLES"),
            "out_of_band": _all("OUT_OF_BAND"),
            "skills": _all("SKILLS"),
            "profiles": catalog.PROFILES,
        }
    )
