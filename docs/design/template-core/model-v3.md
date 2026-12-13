# The v3 model: what the owner's answers changed (2026-12-13)

Status: `tools/model` carries the owner's answers to Q2–Q12 and Q17 (v3 agenda, 2026-12-13), and is
ready for independent review. `make model` exports it to [model/](model/); `tests/test_model.py`
keeps it whole. entities.md §1–§16 are rewritten from this note later (Q13); until then this note
wins where they disagree.

## 1. Terminology (Q5)

Every type, field, id and docstring in `tools/model` uses each of these words in one meaning only.

| Word | Means | Never means |
|---|---|---|
| interface | A contract between two parties (rest, db, web-app, package). Its ids are the answers' vocabulary. | How one side implements it. |
| port | A stack's declared meeting with an interface, in one direction. Abstract: a capability or a provider. | |
| capability | A port through which a stack **offers** an interface (inbound: the app code implements it). | Something an app uses (old §1). |
| provider | A port through which a stack **uses** an interface (outbound: the app code calls it). | A company that runs a service (that is a vendor). |
| offer / use | The two directions (`Direction.OFFER`, `Direction.USE`), and the answer keys `<s>_offers`, `<s>_uses`. | "provide" and "consume" are retired. |
| binding | A port's adapter: the library it is built on (`Port.binding`). A provider's may be generated (§4). | A separate entity (Q6 removed them). |
| adapter | Code that implements a port: the stack-level one is the port's binding; a module's are in its `adapters` layer. | |
| backend | What a provider talks to: a service layer, a vendor, another stack's capability, an external API, local files. | |
| vendor | A company that runs a service a repo uses (S3, Neon, Resend). `BackendKind.VENDOR`: a vendor's product on a standard contract, so it has a stand-in and a generic fake. | A provider. "Hosted" is retired. |
| external | `BackendKind.EXTERNAL`: another party's API whose contract document is committed in the repo (`<s>/contracts/external/`). | |
| contract | An interface's wire format, structured: format, generators, fake, stand-in, env vars. | |
| stand-in | The dev service that replaces a vendor in the checkout (MinIO for S3). | |
| audience | Who outside the repo reaches an offered interface: person, agent, program. | |
| frontend | Derived only: who reaches a selected capability (`Manifest.frontends`). | A type, or a web UI ("UI" is used for that). |
| service | A service layer (db): infrastructure the checkout runs. | A running program in general. |
| dev service | A container in the checkout's compose. | |
| hosts | A workload runs a port (`Workload.hosts`). | Where a vendor runs things. |
| kind | A package kind (app, library, tool). | |
| parameter | A value a repo gives that is not a selection (`project_name`, `web_serving`). | |
| selection / answers | The structure (`Selection`) and its flat file form (`answers.py`). | |
| manifest | What a selection resolves to (`.template/model.json`). | |
| part | A file or directory an entity brings into a repo, with its ownership. | |
| gate / check | A layer's CI; `Gate.check` is its one required check (`gate`). | |

Kept on purpose, and worth an owner look: the profile ids `rest-service`, `mcp-service`, `data-service`,
`crud-service` and `jobs-service` use "service" for an app (their summaries now say "app"), and the
`db` interface shares its id with the `db` service layer (§7, item 2).

## 2. Per answer

| Q | Done or deviated | In the model |
|---|---|---|
| Q2 = a | Done | `python.prov.rest`: supported, binding generated (`openapi-python-client`), backend `rest-external`, verb `python-clients`. Proved by the new `api-client` profile. |
| Q3 = b | Done | Parameter `web_serving` (layer web): `static` supported, `ssr` deferred. `web-next` is a refused stack whose summary points at Q3 and #39; profile `next-app` became `ssr-app` (web + `web_serving: ssr`, deferred). The enhancement issue for ssr does not exist yet. |
| Q4 = a | Ready, not built | Plan in §6. `dk names` is gone from every rule. |
| Q5 = b | Done | §1. `Direction` is offer/use; `not_offered`/`not_used`; `BackendKind.HOSTED` became `VENDOR`; backend ids `s3-vendor`, `postgres-vendor`, `rest-own`, `rest-external`. |
| Q6 = a | Done | One entity per port (`capabilities`, `providers` collections), binding fields on it. Gone: `Binding`, `CapabilityBinding`, `ProviderBinding`, their two collections and refs, the `_ports` agreement check. |
| Q7 = a | Done, derived is the default | §3. |
| Q8 = a | Done | `Selection.parameters`, `StackChoice.example`, `StackChoice.off`; `answers.py` (`to_answers`, `from_answers`, `upgrade_v2`, `V2_KEYS`); table tests both ways, every supported profile round-trips. §5. |
| Q9 = a | Done | Interface `package` (kind library, audience program); `python.cap.package` for library and tool, which their kinds always offer (`PackageKind.offers`); `python-api-check` and `python-build` hang on it; `docs-site` is a second offer (`library-docs`). |
| Q10 = a | Done | §4. rest and storage are generated; db, queue, schedule, datasets stay hand-declared. |
| Q11 = a | Done | `_exhaustive` checks supported stacks only; `_rest_of` is gone; planned stacks declare their intended ports; `mcp` is offer-only. |
| Q12 = a | Done, three deviations (§7) | Child-to-parent only (`hosted_by`, `Stack.verbs/gate/skill/example/kinds/module_kinds`, `Service.dev_services`, `Provider.flag`/`ModuleFlag` are gone; `Provider.module_flag`); no `VerbClass.BINDING`; `Workload.switchable` replaces `derived`; `Entity.since` replaces `Status.NEW`; `Lifecycle.number` has no sentinel; no meaning parsed from ids (`PackageKind.name/has_modules`, `Workload.name`, `Backend.choice`, explicit verb classes); modules in build order (`kinds.py` split out, `TemplateModel` fields reordered); every path a `Part` on its own entity (`parts.py`, `_with_parts`, `_paths` and the "declared" owner are gone); gates, skills, dev services and lifecycles own parts; `Part.when`; an overlap check; ids unique across the model. |
| Q17 = a | Done | `Gate.check = "gate"`; the rule is "its ruleset requires one check, the `gate` job, which needs every other job". |
| Also | Done | `PathEntry.ownership` is `Ownership`. `data/` has one owner: the core's area (`data/PURPOSE.md`); `python.prov.datasets` owns only its code and points at the area through backend `data-dir`. |

**Size.** Types 33 → 27 (abstract 8 → 6; value types added: `Contract`, `Generator`, `Choice`).
Collections 23 → 21. Entities 266 → 243 (counting the old nested ports). Lines: data 2353 → 2070;
types, checks, resolver and exporter 1340 → 1406, plus the new `answers.py` (209).

## 3. Q7: frontends, both variants

- **a, derived (default).** `Interface.audience` (one field on the eight offerable interfaces) plus,
  per selected capability, the providers of other selected stacks whose chosen backend is that
  capability. No type.
- **b, declared.** A `Frontend` entity and `FrontendKind`, nine members, and
  `Capability.frontends`. Built on branch `feat/model-frontends-declared` (one commit on top of this
  one): 28 types, 22 collections, 252 entities, +62 lines.

**Diff.** `full-stack-db` and `ui-on-vendor-plus-mcp`, and every other of the 29 example manifests,
are byte-identical under both variants. For `full-stack-db`:

```json
"frontends": {
  "python.cap.rest": ["program", "web.prov.rest"],
  "python.cap.mcp": ["agent"],
  "python.cap.cli": ["person"],
  "web.cap.web-app": ["person"]
}
```

`ui-on-vendor-plus-mcp` gives `python.cap.mcp: [agent]` and `web.cap.web-app: [person]` under both.
The variants part only off the catalog: when python offers rest while web uses rest on
`rest-external`, b still lists `web.prov.rest` as python's frontend (a declared frontend cannot see
the backend choice); a does not. A test pins a's answer.

**Verdict:** equivalent on the manifests, so derived is the default. b stays unmerged for reference.

## 4. Contracts and generated bindings (Q10)

`Interface.contract: Contract | None`, with `format`, `generators` (one `Generator` per language:
`tool` and the `parts` it brings, `<s>` standing for the using stack's directory), `fake`,
`stand_in` (a dev service) and `env_vars`.

- A provider with a `binding` is hand-declared, which is always allowed.
- A supported provider with no binding is generated. The model refuses it unless its interface's
  contract has a generator for its stack's `language`.
- A capability is always hand-declared (FastAPI, FastMCP, Typer and React are code-first).

| Interface | Contract | Generators | Fake | Stand-in | Env vars |
|---|---|---|---|---|---|
| rest | OpenAPI 3.1 | TypeScript (`<s>/src/api/`), Python (`<s>/src/<package>/clients/`), Swift, Kotlin | a fake adapter per module | none | none |
| storage | S3 API | Python (`<s>/storage.mk`) | in-memory object store | `core.minio` | `S3_*` (4) |
| db | SQL (Postgres) | none: `python.prov.db` stays declared (models, Alembic, the runner) | | | `DATABASE_URL` |
| mcp, package | tool schemas; `__all__` | none (offer-only) | | | |

Generated now: `web.prov.rest`, `python.prov.rest`, `python.prov.storage` (and the planned iOS and
Android rest clients need nothing more). An external backend brings `<s>/contracts/external/`. The
MinIO stand-in moved from python to the core's compose, run on demand, since it belongs to the S3
contract and not to one stack.

## 5. Answers (Q8)

Order as copier asks: core parameters (`project_name`, `description`), `stacks`; per stack
`<s>_kind`, the stack's parameters (`package_name`, `python_version`), `<s>_offers`, `<s>_uses`,
`<s>_<interface>_backend`, `<s>_<workload>`, `<s>_example`; then `services`.

A key appears only for a real choice among supported members:

- `<s>_kind`: more than one supported kind (python: app, library, tool; web has none);
- `<s>_offers`: more than one supported capability; a sole one is always offered (web's
  `web-app`), and what the kind always offers is never listed (a library's `package`);
- `<s>_uses`: the stack has a supported provider;
- `<s>_<interface>_backend`: the used interface has more than one supported backend (today only
  `web_rest_backend: own | external`; db's `vendor` is planned);
- `<s>_<workload>: bool`: a switchable workload that hosts a selected port (`python_worker`);
- `<s>_example: bool`: the kind has modules;
- a parameter with choices: more than one supported choice (so `web_serving` is not stored until
  ssr ships).

A planned member is never an answer, so a planned profile's answers drop it. `from_answers` fills
every unasked key from the only supported option.

**v2 → v3** (`V2_KEYS`, applied by `upgrade_v2`; a test checks it covers every v2 question):

| v2 key | v3 |
|---|---|
| `project_name`, `description`, `package_name`, `python_version` | same keys |
| `stacks` | `stacks` without `db`: db becomes `python_uses: [db]` for a python app, else `services: [db]` |
| `kind` | `python_kind` |
| `interfaces` | `rest`, `mcp`, `cli` → `python_offers`; `worker` → `python_uses: [queue]` (`python_worker: true`) |
| `features` | `data` → `python_uses: [datasets]` |
| `has_docs` | `true` → `python_offers: [docs-site]` |
| `python_example`, `web_example` | same keys |
| `reseed` | hidden, never stored: unchanged |

**As copier defaults.** The bootstrap spike (12.4a) showed copier 9.19.1 exposes the previous
answers during `copier update`. `V3_DEFAULTS` therefore gives each new key one Jinja default, a
pure function of the old keys read as `_external_data.old.<key>` (`_external_data: {old:
.copier-answers.yml}`). Those keys are `stacks`, `python_kind`, `python_offers`, `python_uses`,
`python_worker` and `services`. On a fresh copy `old` is empty, and the defaults fall back to v3's
own. Two tests render them over the same v2 rows and check them:

- they equal `upgrade_v2` on the v2 rows;
- on a fresh copy, they equal the fresh defaults.

Keys whose name and values v3 keeps need no default, because copier keeps the stored answer.

**Moved and retired values.** Copier 9.19.1 silently drops a stored value that is no longer a
choice, and validators see only the filtered list. So v2's `stacks: [python, db]` arrives in v3's
`stacks` as `[python]`, while the raw list is still `_external_data.old.stacks`. The rule:

- **A moved value comes through `_external_data.old`.** `db` moves to `python_uses: [db]` for a
  python app, else to `services: [db]`. Both defaults read the raw old `stacks`, and test rows
  cover both cases.
- **A truly retired choice gets an `_external_data` validator.** It stops the update and names the
  owned removal target (for example the example-off verb), so nothing is dropped silently.

## 6. Q4: the generation plan (not built in this stream)

`tools/model` is the only source. A later stream makes `make dogfood` write these from it, each with
an "is current" test like the export's, and dk only reads the manifest (`dk names` is dropped).

1. **`copier.<layer>.yml`.** Questions in `answers.py`'s order and under its "real choice" rules.
   Choices are the supported members; `when` is the layer and kind condition; validators come from
   `Port.kinds`, `Backend.requires` and stack backends (`rest-own` needs python to offer rest);
   parameters bring `pattern`, `default` and `choices`. Plain YAML and Jinja: no tasks or extensions (D23).
2. **`_exclude` and `_skip_if_exists`.** One generated Jinja condition per owner (layer: in `stacks`;
   kind: `<s>_kind`; capability: in `<s>_offers` or the kind's offers; provider: in `<s>_uses`;
   backend: its `choice` or the sole one; workload: a hosted port selected and not off; example:
   `<s>_example`; gate, skill, lifecycle and dev service: their owner's), with `Part.when` as an `or`.
   Every part is excluded unless its owner's condition holds. Every seeded part goes to
   `_skip_if_exists` and to the reseed `_exclude`, anchored with `/`. `<package>` becomes
   `{{ package_name }}`, and `<s>` the using stack.
3. **`.template/model.json.jinja`.** The manifest, with every entity and path behind the same
   conditions. The proof: render each supported profile and compare it with `resolve()`.
4. **`docs/template/<layer>.md`.** Each layer's verbs, ports, lifecycles and skills, between
   generated markers.
5. **The catalog.** A docs page from `profiles` and their manifests (with the explorer, #114).
6. **Scorecards.** `rules_of(type)` per member; `dk scorecard` reads the manifest and the exported
   rules.
7. **`layer.toml`, `lifecycles.toml`.** Generated for what still reads them (the tiers' axes come
   from the answers' choice sets); dropped once nothing does.

Already in the model for this: every path is a `Part` with ownership and one owner; the selection
rules are data (`kinds`, `PackageKind.offers`, `Backend.choice`, `Workload.switchable`,
`has_modules`, `Part.when`); the keys are in `answers.py`; parameters carry pattern, default and
choices. Still needed: the map from a rendered path to its template source (`.jinja` suffixes,
`{{ package_name }}`), and the v3 file moves the parts already name (`stack.mk` → `layer.mk`).

## 7. Deviations and open points

1. **`Lifecycle.number`** is `str | None` matching `L<n>[a-z]?`, not `int | None`: L9a–L9e exist.
   The sentinel `"new"` is gone (None). Making it an int means renumbering L9a–L9e (owner's call).
2. **Global id uniqueness exempts interfaces.** The `db` interface (`python_uses: [db]`) and the `db`
   service layer (`services: [db]`) share an id. Interfaces never own anything, so a manifest stays
   readable. Options: keep the exemption (as built); rename the interface (`sql`); rename the service.
3. **`layer.toml` and `lifecycles.toml` are not repo parts.** Copier never renders them, and Q4 makes
   the model replace them. The other missing parts are added: `<l>/layer.mk`,
   `docs/template/<l>.md`, `main.json` and `core.yml` (the core gate's), and `services.yaml` on its
   dev service.
4. **Module adapter paths** (`modules/<m>/adapters/*.py`) are not parts: `make module` writes them
   into project code; the template does not render them.
5. **Verb owners moved** so every kind that needs a verb gets it: `python-contract` → the api
   workload (rest or mcp), `python-build` → `python.cap.package` (library and tool). `python/conftest.py`
   moved from the app kind to `python.prov.db`, as v2's excludes have it.
6. **Kind-implied offers** (`PackageKind.offers`) are new: they keep "a library offers its package"
   a fact of the model, not a validator.
7. **Not done here:** the ssr enhancement issue; entities.md (another stream); the generators (§6).
