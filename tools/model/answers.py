"""Answers: the flat copier keys a repo stores, to and from its `Selection` (Q8).

Keys, in the order copier asks them:

- the core's parameters (`project_name`, `description`), then `stacks`;
- per stack `<s>`:
  - `<s>_kind`, when the stack has more than one supported kind;
  - the stack's parameters (`package_name`, `python_version`, `web_serving`);
  - `<s>_offers`, when the kind has an optional supported capability (what the kind always
    offers is never listed: a library's `package`, web's `web-app`);
  - `<s>_uses`, when the kind may use a supported provider;
  - `<s>_<interface>_backend`, when a used interface has more than one supported backend;
  - `<s>_<workload>: bool`, for each switchable workload that hosts a selected port;
  - `<s>_example: bool`, for kinds with modules;
- `services`: services selected on their own.

That is when copier asks. The file also holds a key whenever its value isn't the one reading
would infer (a planned kind or backend, a given parameter), so the mapping is lossless:
`from_answers(to_answers(s)) == s` for every canonical selection, and an answers file that
doesn't read back to itself is reported, never guessed at. Neither direction raises: each
returns its problems.
"""

from tools.model.abstract import Entity, Status
from tools.model.canonical import active_ports
from tools.model.canonical import problems as canonical_problems
from tools.model.model import TemplateModel, answer_key
from tools.model.ports import Capability, Provider
from tools.model.selection import Selection, StackChoice

Answers = dict[str, object]


def _inferred[T: Entity](options: list[T]) -> T | None:
    """What an unasked key reads as: the one supported option, else the one not refused."""
    for pool in (
        [o for o in options if o.status is Status.SUPPORTED],
        [o for o in options if o.status is not Status.REFUSED],
    ):
        if len(pool) == 1:
            return pool[0]
    return None


def _supported[T: Entity](items: list[T]) -> list[T]:
    return [i for i in items if i.status is Status.SUPPORTED]


def _given(model: TemplateModel, layer: str, sel: Selection) -> Answers:
    return {
        p.key: sel.parameters[p.key]
        for p in model.parameters
        if p.layer == layer and p.key in sel.parameters
    }


def _stack_answers(model: TemplateModel, sid: str, choice: StackChoice, sel: Selection) -> Answers:
    a: Answers = {}
    kinds = [k for k in model.package_kinds if k.stack == sid]
    kind = next(k for k in kinds if k.id == choice.kind)
    if len(_supported(kinds)) > 1 or _inferred(kinds) != kind:
        a[answer_key(sid, "kind")] = kind.name
    a |= _given(model, sid, sel)
    allowed = _supported(
        [
            p
            for p in (*model.capabilities, *model.providers)
            if p.stack == sid and (not p.kinds or kind.id in p.kinds)
        ]
    )
    optional = [c for c in allowed if isinstance(c, Capability) and c.interface not in kind.offers]
    if optional or choice.offers:
        a[answer_key(sid, "offers")] = list(choice.offers)
    if any(isinstance(p, Provider) for p in allowed) or choice.uses:
        a[answer_key(sid, "uses")] = list(choice.uses)
    backends = {b.id: b for b in model.backends}
    provs = {p.interface: p for p in model.providers if p.stack == sid}
    for iface, bid in choice.uses.items():
        options = [backends[b] for b in provs[iface].backends]
        if len(_supported(options)) > 1 or _inferred(options) != backends[bid]:
            a[answer_key(sid, iface, "backend")] = backends[bid].choice
    active = active_ports(model, sid, choice)
    for w in model.workloads:
        if w.stack == sid and w.switchable and active & set(w.hosts):
            a[answer_key(sid, w.name)] = w.id not in choice.off
    if kind.has_modules:
        a[answer_key(sid, "example")] = choice.example
    return a


def to_answers(model: TemplateModel, sel: Selection) -> tuple[Answers, list[str]]:
    """Flatten a selection into the answers file's keys.

    Returns:
        The answers in the order copier asks them, and the problems that stopped it (the
        canonical check's; the answers are empty then).
    """
    found = canonical_problems(model, sel)
    if found:
        return {}, found
    a: Answers = _given(model, "core", sel)
    stacks = [s.id for s in model.stacks if s.id in sel.stacks]
    a["stacks"] = stacks
    for sid in stacks:
        a |= _stack_answers(model, sid, sel.stacks[sid], sel)
    a |= {k: v for k, v in sel.parameters.items() if k not in a}
    a["services"] = list(sel.services)
    return a, []


def _strs(value: object, key: str, found: list[str]) -> list[str]:
    if isinstance(value, list | tuple):
        return [str(v) for v in value]
    found.append(f"{key}: {value!r} is not a list")
    return []


def _uses(model: TemplateModel, sid: str, answers: Answers, found: list[str]) -> dict[str, str]:
    backends = {b.id: b for b in model.backends}
    uses: dict[str, str] = {}
    key = answer_key(sid, "uses")
    for iface in _strs(answers.get(key, []), key, found):
        port = next((p for p in model.providers if p.stack == sid and p.interface == iface), None)
        if port is None:
            found.append(f"{key}: {sid} can't use {iface}")
            continue
        options = [backends[b] for b in port.backends]
        bkey = answer_key(sid, iface, "backend")
        if bkey in answers:
            b = next((o for o in options if o.choice == answers[bkey]), None)
        else:
            b = _inferred(options)
        if b is None:
            found.append(f"{bkey}: {answers.get(bkey)!r} is not a backend of {sid}'s {iface}")
            continue
        uses[iface] = b.id
    return uses


def _choice(
    model: TemplateModel, sid: str, answers: Answers, found: list[str]
) -> StackChoice | None:
    kinds = [k for k in model.package_kinds if k.stack == sid]
    key = answer_key(sid, "kind")
    if key in answers:
        kind = next((k for k in kinds if k.name == answers[key]), None)
        if kind is None:
            found.append(f"{key}: {answers[key]!r} is not a kind of {sid}")
    else:
        kind = _inferred(kinds)
        if kind is None:
            found.append(f"{key} is missing")
    if kind is None:
        return None
    key = answer_key(sid, "offers")
    offers = tuple(_strs(answers[key], key, found)) if key in answers else ()
    off = tuple(
        w.id
        for w in model.workloads
        if w.stack == sid and answers.get(answer_key(sid, w.name), True) is False
    )
    key = answer_key(sid, "example")
    example = answers.get(key, True)
    if not isinstance(example, bool):
        found.append(f"{key}: {example!r} is not true or false")
    return StackChoice(
        kind=kind.id,
        offers=offers,
        uses=_uses(model, sid, answers, found),
        off=off,
        example=example is not False,
    )


def from_answers(model: TemplateModel, answers: Answers) -> tuple[Selection, list[str]]:
    """Read an answers file's keys back into a selection.

    Returns:
        The selection, and every problem: unknown keys, values that aren't a choice, the
        canonical check's, and any key that doesn't read back to itself (a key the selection
        doesn't use, a value that isn't the one it means). A file with problems must not be
        resolved.
    """
    found: list[str] = []
    answers = {k: v for k, v in answers.items() if not k.startswith("_")}  # copier's own
    known = set(model.answer_keys())
    found.extend(f"unknown answer key {k}" for k in answers if k not in known)
    params = {p.key for p in model.parameters}
    stacks: dict[str, StackChoice] = {}
    for sid in _strs(answers.get("stacks", []), "stacks", found):
        if sid not in model.ids("stacks"):
            found.append(f"stacks: unknown stack {sid}")
        elif (choice := _choice(model, sid, answers, found)) is not None:
            stacks[sid] = choice
    sel = Selection(
        parameters={k: str(v) for k, v in answers.items() if k in params},
        stacks=stacks,
        services=tuple(_strs(answers.get("services", []), "services", found)),
    )
    if found:
        return sel, found
    back, found = to_answers(model, sel)
    # A parameter is text: YAML reads an unquoted `python_version: 3.14` as a number.
    answers = {k: str(v) if k in params else v for k, v in answers.items()}
    if not found:
        found = [
            f"{k}: {answers.get(k)!r} doesn't read back (as {back.get(k)!r})"
            for k in dict.fromkeys((*answers, *back))
            if answers.get(k) != back.get(k)
        ]
    return sel, found


# v2 key -> what it becomes in v3. dk answers upgrade applies `upgrade_v2`; this table is its
# documentation, and a test keeps it covering every v2 question.
V2_KEYS: dict[str, str] = {
    "project_name": "project_name",
    "description": "description",
    "repo_owner": "(not in the v3 model yet: https://github.com/Richard-Lynch/IaaC/issues/934)",
    "codeowners": "(not in the v3 model yet: https://github.com/Richard-Lynch/IaaC/issues/934)",
    "admin_bypass": "(not in the v3 model yet: https://github.com/Richard-Lynch/template-core/issues/408)",
    "ask_targets": "(not in the v3 model yet: https://github.com/Richard-Lynch/template-core/issues/425)",
    "release_app_id": "(not in the v3 model yet: https://github.com/Richard-Lynch/template-core/issues/408)",
    "stacks": "stacks, without db: db is a service, bound (python_uses: sql) or unbound (services)",
    "package_name": "package_name",
    "kind": "python_kind",
    "python_version": "python_version",
    "interfaces": (
        "rest, mcp, cli -> python_offers; worker -> python_uses: queue (and sql); rest beside web"
        " -> web_uses: [rest], web_rest_backend: own (a v2 web app calls python's API)"
    ),
    "features": "data -> python_uses: datasets",
    "has_docs": "true -> python_offers: docs-site",
    "python_example": "python_example",
    "web_example": "web_example",
    "deploy_runner": "(not in the v3 model yet: https://github.com/Richard-Lynch/template-core/issues/374)",
    "deploy_service": "(not in the v3 model yet: https://github.com/Richard-Lynch/template-core/issues/449)",
    "galaxy_namespace": "(not in the v3 model yet: https://github.com/Richard-Lynch/template-core/issues/45)",
    "collection_name": "(not in the v3 model yet: https://github.com/Richard-Lynch/template-core/issues/45)",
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
    "{% set own = app and 'rest' in ifaces and 'web' in o.get('stacks', []) %}"
)
V3_DEFAULTS: dict[str, str] = {
    "stacks": _OLD + "{{ o.get('stacks', ['python']) | reject('eq', 'db') | list | tojson }}",
    "python_kind": _OLD + "{{ o.get('kind', 'app') }}",
    "python_offers": _OLD
    + "{{ (((ifaces | select('in', ['rest', 'mcp', 'cli']) | list) if app else [])"
    " + (['docs-site'] if o.get('has_docs', false) else [])) | tojson }}",
    "python_uses": _OLD + "{{ ((['sql'] if app and 'db' in o.get('stacks', []) else [])"
    " + (['queue'] if app and 'worker' in ifaces else [])"
    " + (['datasets'] if 'data' in o.get('features', []) else [])) | tojson }}",
    "python_worker": _OLD + "{{ (app and 'worker' in ifaces) | tojson }}",
    "web_uses": _OLD + "{{ (['rest'] if own else []) | tojson }}",
    "web_rest_backend": _OLD + "{{ 'own' }}",
    "services": _OLD + "{{ (['db'] if 'db' in o.get('stacks', []) and not app else []) | tojson }}",
}


def upgrade_v2(model: TemplateModel, v2: Answers) -> tuple[Answers, list[str]]:
    """Map a v2 repo's answers to v3's keys.

    Returns:
        The v3 answers for the same repo, and any problems (then the answers are empty).
    """
    found: list[str] = []
    stacks = _strs(v2.get("stacks", []), "stacks", found)
    params = {k: str(v2[k]) for k in ("project_name", "description") if k in v2}
    choices: dict[str, StackChoice] = {}
    services: list[str] = []
    kind = str(v2.get("kind", "app"))
    app = "python" in stacks and kind == "app"
    interfaces = _strs(v2.get("interfaces", []), "interfaces", found) if app else []
    if "python" in stacks:
        params |= {k: str(v2[k]) for k in ("package_name", "python_version") if k in v2}
        offers = [i for i in interfaces if i in {"rest", "mcp", "cli"}]
        if v2.get("has_docs"):
            offers.append("docs-site")
        uses: dict[str, str] = {}
        if app and "db" in stacks:
            uses["sql"] = "postgres-service"
        if "worker" in interfaces:
            uses["queue"] = "queue-postgres"
        if "data" in _strs(v2.get("features", []), "features", found):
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
        rest = {"rest": "rest-own"} if "rest" in interfaces else {}
        choices["web"] = StackChoice(
            kind="web.app", uses=rest, example=bool(v2.get("web_example", True))
        )
    if found:
        return {}, found
    sel = Selection(parameters=params, stacks=choices, services=tuple(services))
    return to_answers(model, sel)
