# The v3 model: what the owner's answers changed (2026-12-13)

Status: `tools/model` carries the owner's answers to Q2–Q12 and Q17 (v3 agenda, 2026-12-13), and
the fixes from the Codex and Fable reviews of PR #134 (§8). `make model` exports it to [model/](model/); `tests/test_model.py`
keeps it whole. entities.md (revision 4) is current: its §1–§11 state this model (Q13), and this note
records what the answers changed. Where either disagrees with `tools/model`, the model wins.

## 1. Terminology (Q5)

Every type, field, id and docstring in `tools/model` uses each of these words in one meaning only.

| Word | Means | Never means |
|---|---|---|
| interface | A contract between two parties (rest, sql, web-app, package). Its ids are the answers' vocabulary. | How one side implements it. |
| port | A stack's declared meeting with an interface, in one direction. Abstract: a capability or a provider. | |
| capability | A port through which a stack **offers** an interface (inbound: the app code implements it). | Something an app uses (old §1). |
| provider | A port through which a stack **uses** an interface (outbound: the app code calls it). | A company that runs a service (that is a vendor). |
| offer / use | The two directions (`Direction.OFFER`, `Direction.USE`), and the answer keys `<s>_offers`, `<s>_uses`. | "provide" and "consume" are retired. |
| binding | A port's adapter: the library it is built on (`Port.binding`). A provider's may be generated (§4). | A separate entity (Q6 removed them). |
| adapter | Code that implements a port: the stack-level one is the port's binding; a module's are in its `adapters` ring. | |
| backend | What a provider talks to: a service layer, a vendor, another stack's capability, an external API, local files. | |
| vendor | A company that runs a service a repo uses (S3, Neon, Resend). `BackendSource.VENDOR`: a vendor's product on a standard contract, so it has a stand-in and a generic fake. | A provider. "Hosted" is retired. |
| external | `BackendSource.EXTERNAL`: another party's API whose contract document is committed in the repo (`<s>/contracts/external/`). | |
| contract | An interface's wire format, structured: format, generators, fake, stand-in, env vars. | |
| stand-in | The dev service that replaces a vendor in the checkout (MinIO for S3). | |
| audience | Who outside the repo reaches an offered interface: person, agent, program. | |
| frontend | Derived only: who reaches a selected capability (`Manifest.frontends`: its audience, and the providers of other stacks that use it). | A type, or a web UI ("UI" is used for that). |
| service | A service layer (`db`, which runs Postgres): infrastructure the checkout runs. A stack reaches it through the `sql` interface. | A running program in general. |
| dev service | A container in the checkout's compose. | |
| hosts | A workload runs a port (`Workload.hosts`). | Where a vendor runs things. |
| kind | A package kind (app, library, tool). | An interface's family (`Interface.family`), a backend's source (`Backend.source`), a module's scaffold. |
| layer | A repo layer: the core, a stack, a service. | A ring inside a module. |
| ring | A hexagonal ring inside a module (domain, ports, application, adapters; web's ui). | |
| scaffold | A shape `make module` gives a module (feature, cli, integration). | |
| role | What a verb is to its owner: build, publish, smoke, serve, off (`Verb.role`). | |
| parameter | A value a repo gives that is not a selection (`project_name`, `web_serving`). | |
| selection / answers | The structure (`Selection`) and its flat file form (`answers.py`). | |
| manifest | What a selection resolves to (`.template/model.json`). | |
| part | A file or directory an entity brings into a repo, with its ownership. | |
| gate / check | A layer's CI jobs; the core gate's `check` (`gate`) is the repo's one required check. | |

The profiles that were `*-service` are now `rest-app`, `mcp-app`, `data-app`, `crud-app` and
`jobs-app`; the planned client profiles are `ios-client` and `android-client`, since `ios-app` and
`android-app` are interfaces. Every id is unique in the whole model, with no exemption: the owner
renamed the `db` interface to `sql`, and the service, its `db-*` verbs and `db/` keep `db`.

## 2. Per answer

| Q | Done or deviated | In the model |
|---|---|---|
| Q2 = a | Done | `python.prov.rest`: supported, binding generated (`openapi-python-client`), backend `rest-external`, verb `python-clients`. Proved by the new `api-client` profile. |
| Q3 = b | Done | Parameter `web_serving` (layer web): `static` supported, `ssr` deferred. `web-next` is a refused stack whose summary points at Q3 and #39; profile `next-app` became `ssr-app` (web + `web_serving: ssr`, deferred). The enhancement issue for ssr does not exist yet. |
| Q4 = a | Ready, not built | Plan in §6. `dk names` is gone from every rule. |
| Q5 = b | Done | §1. `Direction` is offer/use; `not_offered`/`not_used`; `BackendKind.HOSTED` became `BackendSource.VENDOR`; `Interface.family`, `Backend.source`, `Ring` and `Scaffold` keep `kind` and `layer` to one meaning each; backend ids `s3-vendor`, `postgres-vendor`, `rest-own`, `rest-external`. |
| Q6 = a | Done | One entity per port (`capabilities`, `providers` collections), binding fields on it. Gone: `Binding`, `CapabilityBinding`, `ProviderBinding`, their two collections and refs, the `_ports` agreement check. |
| Q7 = a | Done, derived is the default | §3. |
| Q8 = a | Done | `Selection.parameters`, `StackChoice.example`, `StackChoice.off`; `answers.py` (`to_answers`, `from_answers`, `upgrade_v2`, `V2_KEYS`); table tests both ways; every profile round-trips; lossless or rejected. §5. |
| Q9 = a | Done | Interface `package` (kind library, audience program); `python.cap.package` for library and tool, which their kinds always offer (`PackageKind.offers`); `python-api-check` and `python-build` hang on it; `docs-site` is a second offer (`library-docs`). |
| Q10 = a | Done | §4. rest and storage are generated; sql, queue, schedule, datasets stay hand-declared. |
| Q11 = a | Done | `_exhaustive` checks supported stacks only; `_rest_of` is gone; planned stacks declare their intended ports; `mcp` is offer-only. |
| Q12 = a | Done, three deviations (§7) | Child-to-parent only (`hosted_by`, `Stack.verbs/gate/skill/example/kinds/module_kinds`, `Service.dev_services`, `Provider.flag`/`ModuleFlag` are gone; `Provider.module_flag`); no `VerbClass.BINDING`; `Workload.switchable` replaces `derived`; `Entity.since` replaces `Status.NEW`; `Lifecycle.number` has no sentinel; no meaning parsed from ids (`PackageKind.name/has_modules`, `Workload.name`, `Backend.choice`, explicit verb classes); modules in build order (`kinds.py` split out, `TemplateModel` fields reordered); every path a `Part` on its own entity (`parts.py`, `_with_parts`, `_paths` and the "declared" owner are gone); gates, skills, dev services and lifecycles own parts; `Part.when`; an overlap check; ids unique across the model. |
| Q17 = a | Done (per repo, fixed in review) | One required check per repo: the core gate's `check: gate`, an aggregator job in the repo's one CI workflow (`ci.yml`) that needs every selected gate's jobs. Each gate's `ref` names the constant that pins its shared workflows (`workflows_ref`, `workflows_web_ref`), so the repo and tag have one source. Layer gates are jobs only; `ci-python.json` and `ci-web.json` are gone, and `main.json` requires `gate` alone. The model refuses a second `check`. |
| Also | Done | `PathEntry.ownership` is `Ownership`. `data/` has one owner: the core's area (`data/PURPOSE.md`); `python.prov.datasets` owns only its code and points at the area through backend `data-dir`. |

**Size.** Types 33 → 28 (abstract 8 → 6; `Constant` is new; value types added: `Contract`,
`Generator`, `Choice`, `Reach`). Collections 23 → 22 (`constants` is new). Entities 266 → 251
(counting the old nested ports). Lines: data 2353 → 2177; types, checks, resolver and exporter
1340 → 1548, plus `answers.py` (305) and `canonical.py` (161), both new.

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
  "python.cap.rest": {"audience": ["program"], "providers": ["web.prov.rest"]},
  "python.cap.mcp": {"audience": ["agent"], "providers": []},
  "python.cap.cli": {"audience": ["person"], "providers": []},
  "web.cap.web-app": {"audience": ["person"], "providers": []}
}
```

(The comparison ran when `frontends` was one flat list; review split it into audience and
providers, the same split under either variant.)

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
| sql | SQL (Postgres) | none: `python.prov.sql` stays declared (models, Alembic, the runner) | | | `DATABASE_URL` |
| mcp, package | tool schemas; `__all__` | none (offer-only) | | | |

Generated now: `web.prov.rest`, `python.prov.rest`, `python.prov.storage` (and the planned iOS and
Android rest clients need nothing more). An external backend brings `<s>/contracts/external/`,
placed once in each stack that uses it; no manifest keeps a `<s>` or `<package>` placeholder. The
MinIO stand-in moved from python to the core's compose, run on demand, since it belongs to the S3
contract and not to one stack.

## 5. Answers (Q8)

Order as copier asks: core parameters (`project_name`, `description`), `stacks`; per stack
`<s>_kind`, the stack's parameters (`package_name`, `python_version`), `<s>_offers`, `<s>_uses`,
`<s>_<interface>_backend`, `<s>_<workload>`, `<s>_example`; then `services`.

Copier asks a key only for a real choice:

- `<s>_kind`: the stack has more than one supported kind (python: app, library, tool);
- `<s>_offers`: the kind has an optional supported capability. What the kind always offers is
  never listed (`PackageKind.offers`: a library's and a tool's `package`, a tool's `cli`, web's
  `web-app`);
- `<s>_uses`: the kind may use a supported provider;
- `<s>_<interface>_backend`: the used interface has more than one supported backend (today only
  `web_rest_backend: own | external`; sql's `vendor` is planned);
- `<s>_<workload>: bool`: a switchable workload that hosts a selected port (`python_worker`);
- `<s>_example: bool`: the kind has modules.

**Lossless or rejected.** The file also holds a key whenever its value isn't what reading would
infer, and reading an unasked key takes the one supported option, else the one not refused. Given
parameters are always kept, so `web_serving: ssr` survives, and a planned profile (`ios-client`)
round-trips too. Before either direction runs, `canonical.problems` rejects a selection that isn't
canonical:

- a foreign kind, stack, offer, backend or service;
- an offer the kind already makes, or a service a backend implies;
- `off` on a workload of another stack, or one that hosts nothing selected;
- `example: false` on a kind without modules;
- a backend's `requires` not met (queue needs sql: the migration runner owns procrastinate's
  tables; schedules need the queue);
- a parameter that is unknown, unselected, off its pattern, or not a choice.

`from_answers` reports what it can't read: unknown keys, values that aren't choices, wrong types,
and any key that doesn't read back to itself. `to_answers`, `from_answers`, `upgrade_v2` and
`resolve` never raise; they return problems, and a manifest with problems has nothing else set.

**v2 → v3** (`V2_KEYS`, applied by `upgrade_v2`; a test checks it covers every v2 question):

| v2 key | v3 |
|---|---|
| `project_name`, `description`, `package_name`, `python_version` | same keys |
| `stacks` | `stacks` without `db`: db becomes `python_uses: [sql]` for a python app, else `services: [db]` |
| `kind` | `python_kind` |
| `interfaces` | `rest`, `mcp`, `cli` → `python_offers`; `worker` → `python_uses: [queue]` (and `sql`, which v2's worker required through db; `python_worker: true`); `rest` with web → `web_uses: [rest]`, `web_rest_backend: own` (a v2 web app always calls python's API) |
| `features` | `data` → `python_uses: [datasets]` |
| `has_docs` | `true` → `python_offers: [docs-site]` |
| `python_example`, `web_example` | same keys |
| `reseed` | hidden, never stored: unchanged |

**As copier defaults.** The bootstrap spike (12.4a) showed copier 9.19.1 exposes the previous
answers during `copier update`. `V3_DEFAULTS` therefore gives each new key one Jinja default, a
pure function of the old keys read as `_external_data.old.<key>` (`_external_data: {old:
.copier-answers.yml}`). Those keys are `stacks`, `python_kind`, `python_offers`, `python_uses`,
`python_worker`, `web_uses`, `web_rest_backend` and `services`. On a fresh copy `old` is empty, and the defaults fall back to v3's
own. Two tests render them over the same v2 rows and check them:

- they equal `upgrade_v2` on the v2 rows;
- on a fresh copy, they equal the fresh defaults.

Keys whose name and values v3 keeps need no default, because copier keeps the stored answer.

**Moved and retired values.** Copier 9.19.1 silently drops a stored value that is no longer a
choice, and validators see only the filtered list. So v2's `stacks: [python, db]` arrives in v3's
`stacks` as `[python]`, while the raw list is still `_external_data.old.stacks`. The rule:

- **A moved value comes through `_external_data.old`.** `db` moves to `python_uses: [sql]` for a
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

Already in the model for this: the fleet constants (`constants`: `cooldown_days`,
`coverage_floor`, the library Pythons, the workflow pins with their Renovate annotations; a test
keeps them equal to the copier files until the files are generated, pins aside); every path is a
`Part` with ownership and one owner, directories naming in `excludes` what others bring under them; the selection
rules are data (`kinds`, `PackageKind.offers`, `Backend.choice`, `Workload.switchable`,
`has_modules`, `Part.when`); the keys are in `answers.py`; parameters carry pattern, default and
choices. Still needed: the map from a rendered path to its template source (`.jinja` suffixes,
`{{ package_name }}`), and the v3 file moves the parts already name (`stack.mk` → `layer.mk`).

## 7. Deviations and open points

1. **`Lifecycle.number`** is `str | None` matching `L<n>[a-z]?`, not `int | None`: L9a–L9d exist.
   The sentinel `"new"` is gone (None). Making it an int means renumbering L9a–L9d (owner's call).
2. **Ids are unique in the whole model.** The owner settled the collision by renaming the `db`
   interface to `sql` (`python_uses: [sql]`, `python.prov.sql`); the service layer stays `db`. The
   interface exemption is gone.
3. **`layer.toml` and `lifecycles.toml` are not repo parts.** Copier never renders them, and Q4 makes
   the model replace them. The other missing parts are added: `<l>/layer.mk`,
   `docs/template/<l>.md`, `main.json` and `ci.yml` (the core gate's), and `services.yaml` on its
   dev service.
4. **Module adapter paths** (`modules/<m>/adapters/*.py`) are not parts: `make module` writes them
   into project code; the template does not render them.
5. **Verb owners moved** so every kind that needs a verb gets it: `python-contract` → the api
   workload (rest or mcp), `python-build` → `python.wheel`, the one artifact of library and tool
   (`python.tool-release` is gone: the same wheel, released per its kind). `python/conftest.py`
   moved from the app kind to `python.prov.sql`, as v2's excludes have it.
6. **Kind-implied offers** (`PackageKind.offers`) are new: they keep "a library offers its package"
   a fact of the model, not a validator.
7. **Not done here:** the ssr enhancement issue; the generators (§6). entities.md was rewritten afterwards (revision 4).

## 8. Review fixes (Codex and Fable on #134)

Each finding was checked against the code first; all of these were real.

| # | Finding | Fix |
|---|---|---|
| 1 | `resolve` and the answers raised on bad input (foreign kind, unknown backend, `StopIteration`, ignored unknown keys) | `canonical.py` checks every selection first; every function returns problems instead of raising (tested over bad selections and answers files) |
| 2 | Backend parts came twice, once with `<s>/` | Backends' parts come only through `TemplateModel.brought`, once per using stack; `<package>` becomes the package name; a test asserts no `<`/`>` anywhere and the full path set |
| 3 | Q17 per repo | §2 Q17 |
| 4 | `upgrade_v2` dropped web's use of python's rest | `web_uses: [rest]`, `web_rest_backend: own` when python offers rest; `V3_DEFAULTS` too |
| 5 | Round trip lossy (`ssr`, `ios-app`, `off`, `example`, inserted offers) | §5: lossless or rejected; web's `web-app` and the clients' apps are kind offers, never inserted |
| 6 | Duplicate ports, kind names, backend choices, answer keys | Unique per `(stack, direction, interface)`, per stack, per interface, and over the whole answer-key space |
| 7 | Backend shape, capability/interface, supported-on-planned | `_backends` and `_supported` |
| 8 | queue without its migration runner | `queue-postgres` requires `sql` |
| 9 | Generator and backend parts skipped `when` and references; subtree overlaps | Every part goes through `all_parts`/`brought`; directories declare `excludes` (`modules/common/`, `tests/modules/common/`); the overlap check covers subtrees |
| 10 | Two-way refs (`Artifact.build/publish/workloads`, `Example.off`, `Workload.smoke/dev_verb`) | Stored once: `Verb.role` on the owner's verbs, `Workload.artifact`; the model checks one build and one off verb each |
| 11 | Workload switches checked globally | Scoped to their stack; an inactive switch is rejected |
| 12 | Ownership closure (operations owned by gates) | Verbs, lifecycles, skills and every `when` may name only selectors (`*selectors`), so one pass resolves them |
| 13 | Fleet constants | `Constant` and `constants` (§6) |
| 14 | Export freshness skipped two files | The test covers `model.schema.json` and `types.json` too |
| P2 | Skills and lifecycles listed without their files | `Operation.when` (`template-module`, the module lifecycles and verbs come only with a modular kind); a test checks every listed skill has its file |
| P2 | `kind` and `layer` meanings; `*-service` profiles | §1 |
| P2 | `frontends` mixed audience and ids | `Reach{audience, providers}` |
| P2 | Stale rules | Skill's "names its lifecycles", Capability's "or the image's entrypoint" reworded or removed |
| P2 | `mod-integration` had no `uses` | `uses: [rest]` |
| P1 | `db` id collision (Codex 11, Fable 10) | Owner: the interface is now `sql`; no exemption (§7, item 2) |

**Codex round 2** (on a18ee90; all 19 round-1 findings closed):

| # | Finding | Fix |
|---|---|---|
| 20 | `from_answers` refused copier's `_commit` and `_src_path` | Keys starting `_` are copier's and are skipped; a test upgrades app-any-deck's real v2 answers file and reads the result back with copier's keys in it |
| 21 | Manifests dropped `Part.excludes` | `PathEntry.excludes`, expanded (`rest-app`'s `modules/common/` lists `adapters/db.py`, sql's, though unselected) |
| 22 | The required check could be made conditional; role verbs too | The core gate's check refuses a `when`; a role verb (build, publish, smoke, serve, off) can't be conditional, and is supported whenever its owner is (round 3: a planned build verb left `rest-app`'s image unbuildable), so it comes whenever its owner does |
| 23 | Constants' keys skipped the answer-key check | `answer_keys()` includes them |

**Fable round 2** (mergeable; four P2s, folded in):

| Finding | Fix |
|---|---|
| `Gate.workflow` named `workflows/...` while the constant says `workflows-python`; `core.yml` misnamed | `Gate.ref` names the pinning constant (with its Renovate dependency, checked) and `workflow` is a path in that repo; the repo-wide file is `ci.yml` |
| `resolve` recomputed `package_name`'s default | `canonical.parameter` renders the parameter's own Jinja default, as copier does (`jinja2` is now a declared dev dependency) |
| `python.wheel`'s destination | Names both: a library's to PyPI, a tool's to a git tag |
| An unquoted `python_version: 3.14` didn't read back | Parameters are compared as text |

## 9. Known gaps (for issues)

1. `web-contract` (regenerates a client) and `python-contract` (writes the offered contract) share a
   suffix with two meanings; `python-clients` is the using side's name. Rename `web-contract` →
   `web-clients`.
2. Verb grammar is declared, not checked: `module-deps*` are python's but not `python-*`; the `db-*`
   prefix names two owners (`python.prov.sql`'s shared verbs, the service's own).
3. `upgrade_v2` and `V3_DEFAULTS` are two hand-kept forms of one mapping, reconciled by tests over
   fixtures; generate the Jinja from one table, and run it over the fleet's real answers files.
4. About a hundred rules are marked declared (D) with no check yet: an offered interface names an
   audience, a provider has a fake, `Generator.language` names a stack's language, every supported
   port and kind is in a supported profile.
5. Generation readiness: the path → template-source map; question text and labels for the derived
   questions; `compose.yaml`'s include list from `dev_services`; how `Verb.v2_name` aliases are kept.
6. `python.tool` has no release lifecycle yet (#68).
7. More negative tests: a dangling reference, "both declared and n/a", a foreign `Port.kinds`, a
   stand-in that isn't a dev service, a fuzz that `resolve` never raises.
