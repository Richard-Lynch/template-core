"""Answers: the flat copier keys a repo stores, to and from its `Selection` (Q8).

Keys, in the order copier asks them:

- the core's parameters (`project_name`, `description`), then `stacks`;
- per stack `<s>`:
  - `<s>_kind`, only when the stack has more than one supported kind;
  - the stack's parameters (`package_name`, `python_version`), each only when it is a real choice;
  - `<s>_offers`, only when the stack has more than one supported capability (a sole one is
    always offered), never listing what the kind always offers;
  - `<s>_uses`, when the stack has a supported provider;
  - `<s>_<interface>_backend`, only when a used interface has more than one supported backend;
  - `<s>_<workload>: bool`, for each switchable workload that hosts a selected port;
  - `<s>_example: bool`, for kinds with modules;
- `services`: services selected on their own.

A planned member is never an answer: a key appears only for a real choice among supported ones.
`upgrade_v2` maps a v2 repo's answers to v3's; `dk answers upgrade` will run it.
"""

from tools.model.abstract import Entity, Status
from tools.model.model import TemplateModel
from tools.model.selection import Selection, StackChoice

Answers = dict[str, object]


def _supported[T: Entity](items: list[T]) -> list[T]:
    return [i for i in items if i.status is Status.SUPPORTED]


def _key(*parts: str) -> str:
    return "_".join(p.replace("-", "_") for p in parts)


def _stack_answers(
    model: TemplateModel, sid: str, choice: StackChoice, given: dict[str, str]
) -> Answers:
    a: Answers = {}
    kinds = [k for k in model.package_kinds if k.stack == sid]
    kind = next(k for k in kinds if k.id == choice.kind)
    caps = [c for c in model.capabilities if c.stack == sid]
    provs = [p for p in model.providers if p.stack == sid]
    if len(_supported(kinds)) > 1:
        a[_key(sid, "kind")] = kind.name
    a |= _parameters(model, sid, choice.kind, given)
    if len(_supported(caps)) > 1:
        a[_key(sid, "offers")] = list(choice.offers)
    if _supported(provs):
        a[_key(sid, "uses")] = list(choice.uses)
    backends = {b.id: b for b in model.backends}
    for iface, backend in choice.uses.items():
        port = next((p for p in provs if p.interface == iface), None)
        options = _supported([backends[b] for b in port.backends]) if port else []
        if len(options) > 1:
            a[_key(sid, iface, "backend")] = backends[backend].choice
    offered = set(choice.offers) | set(kind.offers)
    ports = {c.id for c in caps if c.interface in offered}
    ports |= {p.id for p in provs if p.interface in choice.uses}
    for w in model.workloads:
        if w.stack == sid and w.switchable and ports & set(w.hosts):
            a[_key(sid, w.name)] = w.id not in choice.off
    if kind.has_modules:
        a[_key(sid, "example")] = choice.example
    return a


def _parameters(
    model: TemplateModel, layer: str, kind: str | None, given: dict[str, str]
) -> Answers:
    """The layer's parameters that are asked, with their values in `given` (None if not)."""
    return {
        p.key: given.get(p.key)
        for p in model.parameters
        if p.layer == layer
        and (not p.kinds or kind in p.kinds)
        and (not p.choices or len(p.supported()) > 1)
    }


def to_answers(model: TemplateModel, sel: Selection) -> Answers:
    """Flatten a selection into the answers file's keys.

    Returns:
        The answers, in the order copier asks them; parameters only where given.
    """
    a: Answers = {}
    a |= _parameters(model, "core", None, sel.parameters)
    a["stacks"] = [s.id for s in model.stacks if s.id in sel.stacks]
    for sid in a["stacks"]:
        choice = sel.stacks[sid]
        if choice.kind not in model.ids("package_kinds"):
            continue
        a |= _stack_answers(model, sid, choice, sel.parameters)
    a["services"] = list(sel.services)
    return {k: v for k, v in a.items() if v is not None}


def _choice(model: TemplateModel, sid: str, answers: Answers) -> StackChoice:
    kinds = [k for k in model.package_kinds if k.stack == sid]
    name = answers.get(_key(sid, "kind"))
    only = _supported(kinds)
    kind = next(k for k in kinds if k.name == name) if name else _one(only, f"{sid}_kind")
    caps = _supported([c for c in model.capabilities if c.stack == sid])
    key = _key(sid, "offers")
    if key in answers:
        offers = tuple(_strs(answers[key]))
    else:
        offers = tuple(c.interface for c in caps[:1] if len(caps) == 1)
        offers = tuple(i for i in offers if i not in kind.offers)
    backends = {b.id: b for b in model.backends}
    uses: dict[str, str] = {}
    for iface in _strs(answers.get(_key(sid, "uses"), [])):
        port = next(p for p in model.providers if p.stack == sid and p.interface == iface)
        options = _supported([backends[b] for b in port.backends])
        picked = answers.get(_key(sid, iface, "backend"))
        b = next(o for o in options if o.choice == picked) if picked else _one(options, iface)
        uses[iface] = b.id
    off = tuple(
        w.id
        for w in model.workloads
        if w.stack == sid and w.switchable and answers.get(_key(sid, w.name)) is False
    )
    example = answers.get(_key(sid, "example"), True)
    return StackChoice(kind=kind.id, offers=offers, uses=uses, off=off, example=bool(example))


def from_answers(model: TemplateModel, answers: Answers) -> Selection:
    """Read an answers file's keys back into a selection.

    Returns:
        The selection the answers describe.
    """
    keys = {p.key for p in model.parameters}
    return Selection(
        parameters={k: str(v) for k, v in answers.items() if k in keys},
        stacks={sid: _choice(model, sid, answers) for sid in _strs(answers.get("stacks", []))},
        services=tuple(_strs(answers.get("services", []))),
    )


def _one[T](options: list[T], what: str) -> T:
    if len(options) != 1:
        msg = f"{what}: no answer, and {len(options)} supported options"
        raise ValueError(msg)
    return options[0]


def _strs(value: object) -> list[str]:
    return [str(v) for v in value] if isinstance(value, list | tuple) else []


# v2 key -> what it becomes in v3. dk answers upgrade applies `upgrade_v2`; this table is its
# documentation, and a test keeps it covering every v2 question.
V2_KEYS: dict[str, str] = {
    "project_name": "project_name",
    "description": "description",
    "stacks": "stacks, without db: db is a service, bound (python_uses: db) or unbound (services)",
    "package_name": "package_name",
    "kind": "python_kind",
    "python_version": "python_version",
    "interfaces": "rest, mcp, cli -> python_offers; worker -> python_uses: queue (and db)",
    "features": "data -> python_uses: datasets",
    "has_docs": "true -> python_offers: docs-site",
    "python_example": "python_example",
    "web_example": "web_example",
    "reseed": "(hidden, never stored: unchanged)",
}


# The same mapping as copier defaults (the bootstrap spike, 12.4a): during `copier update` the v2
# answers are `_external_data.old` (`_external_data: {old: .copier-answers.yml}`), so each new v3
# key's default is a pure function of the old keys. On a fresh copy `old` is empty and these fall
# back to v3's own defaults. Keys whose name and values v3 keeps (project_name, description,
# package_name, python_version, python_example, web_example) need none: copier keeps the stored
# answer. A stored value that is no longer a choice is dropped by copier (`stacks: [python, db]`
# arrives as `[python]`), so a moved value is read from the raw `_external_data.old` (model-v3.md
# §5).
_OLD = (
    "{% set o = _external_data.old or {} %}"
    "{% set py = 'python' in o.get('stacks', ['python']) %}"
    "{% set app = py and o.get('kind', 'app') == 'app' %}"
    "{% set ifaces = o.get('interfaces', ['rest', 'mcp']) %}"
)
V3_DEFAULTS: dict[str, str] = {
    "stacks": _OLD + "{{ o.get('stacks', ['python']) | reject('eq', 'db') | list | tojson }}",
    "python_kind": _OLD + "{{ o.get('kind', 'app') }}",
    "python_offers": _OLD
    + "{{ (((ifaces | select('in', ['rest', 'mcp', 'cli']) | list) if app else [])"
    " + (['docs-site'] if o.get('has_docs', false) else [])) | tojson }}",
    "python_uses": _OLD + "{{ ((['db'] if app and 'db' in o.get('stacks', []) else [])"
    " + (['queue'] if app and 'worker' in ifaces else [])"
    " + (['datasets'] if 'data' in o.get('features', []) else [])) | tojson }}",
    "python_worker": _OLD + "{{ (app and 'worker' in ifaces) | tojson }}",
    "services": _OLD + "{{ (['db'] if 'db' in o.get('stacks', []) and not app else []) | tojson }}",
}


def upgrade_v2(model: TemplateModel, v2: Answers) -> Answers:
    """Map a v2 repo's answers to v3's keys.

    Returns:
        The v3 answers for the same repo.
    """
    stacks = _strs(v2.get("stacks", []))
    params = {k: str(v2[k]) for k in ("project_name", "description") if k in v2}
    choices: dict[str, StackChoice] = {}
    services: list[str] = []
    kind = str(v2.get("kind", "app"))
    app = "python" in stacks and kind == "app"
    if "python" in stacks:
        params |= {k: str(v2[k]) for k in ("package_name", "python_version") if k in v2}
        interfaces = _strs(v2.get("interfaces", []))
        offers = [i for i in interfaces if i in {"rest", "mcp", "cli"}] if app else []
        if v2.get("has_docs"):
            offers.append("docs-site")
        uses: dict[str, str] = {}
        if app and "db" in stacks:
            uses["db"] = "postgres-service"
        if app and "worker" in interfaces:
            uses["queue"] = "queue-postgres"
        if "data" in _strs(v2.get("features", [])):
            uses["datasets"] = "data-dir"
        choices["python"] = StackChoice(
            kind=f"python.{kind}",
            offers=tuple(offers),
            uses=uses,
            example=bool(v2.get("python_example", True)),
        )
    if "db" in stacks and not app:
        services.append("db")
    if "web" in stacks:
        choices["web"] = StackChoice(
            kind="web.app", offers=("web-app",), example=bool(v2.get("web_example", True))
        )
    sel = Selection(parameters=params, stacks=choices, services=tuple(services))
    return to_answers(model, sel)
