"""The real metadata: every interface, layer, binding and operation template-core has or plans."""

from tools.model.data import catalog, core, interfaces, planned, python, services, web
from tools.model.model import TemplateModel


def build() -> TemplateModel:
    """Assemble and check the whole model.

    Returns:
        The model, checked for unique ids, resolving references and exhaustive ports.
    """
    parts = (core, python, web, services, planned)
    return TemplateModel(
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
