"""The real metadata: every interface, layer, binding and operation template-core has or plans."""

from tools.model.abstract import Entity
from tools.model.data import catalog, core, interfaces, planned, python, services, web
from tools.model.data.parts import PARTS
from tools.model.model import VIRTUAL, TemplateModel


def build() -> TemplateModel:
    """Assemble and check the whole model.

    Returns:
        The model, checked for unique ids, resolving references and exhaustive ports.
    """
    parts = (core, python, web, services, planned)
    model = TemplateModel(
        interfaces=interfaces.INTERFACES,
        core=(core.CORE,),
        stacks=tuple(p.STACK for p in (python, web)) + planned.STACKS,
        services=services.SERVICES,
        capability_bindings=sum((p.CAPABILITY_BINDINGS for p in parts), ()),
        provider_bindings=sum((p.PROVIDER_BINDINGS for p in parts), ()),
        backends=sum((p.BACKENDS for p in parts), ()),
        frontends=sum((p.FRONTENDS for p in parts), ()),
        package_kinds=sum((p.PACKAGE_KINDS for p in parts), ()),
        artifacts=sum((p.ARTIFACTS for p in parts), ()),
        workloads=sum((p.WORKLOADS for p in parts), ()),
        dev_services=sum((p.DEV_SERVICES for p in parts), ()),
        module_layers=sum((p.MODULE_LAYERS for p in parts), ()),
        module_kinds=sum((p.MODULE_KINDS for p in parts), ()),
        module_flags=sum((p.MODULE_FLAGS for p in parts), ()),
        examples=sum((p.EXAMPLES for p in parts), ()),
        verbs=sum((p.VERBS for p in parts), ()),
        gates=sum((p.GATES for p in parts), ()),
        lifecycles=sum((p.LIFECYCLES for p in parts), ()),
        lifecycle_workflows=sum((p.LIFECYCLE_WORKFLOWS for p in parts), ()),
        out_of_band=sum((p.OUT_OF_BAND for p in parts), ()),
        skills=sum((p.SKILLS for p in parts), ()),
        profiles=catalog.PROFILES,
    )
    return _with_parts(model)


def _with_parts(model: TemplateModel) -> TemplateModel:
    """Attach each entity's files from PARTS, refusing any owner the model doesn't have.

    Returns:
        A new model whose entities carry their parts.
    """
    known = {e.id for e in model.collection("*owners")}
    unknown = sorted(set(PARTS) - known)
    if unknown:
        msg = f"PARTS names entities the model doesn't have: {unknown}"
        raise ValueError(msg)
    update: dict[str, tuple[Entity, ...]] = {}
    for name in VIRTUAL["*owners"]:
        items: tuple[Entity, ...] = getattr(model, name)
        update[name] = tuple(
            e.model_copy(update={"parts": PARTS[e.id]}) if e.id in PARTS else e for e in items
        )
    return model.model_copy(update=update)
