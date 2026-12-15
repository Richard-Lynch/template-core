# The entity model (#95)

**Status:** v3.0.0 design, revision 4 (2026-12-13). The decision log (§12) is binding. §1–§11 state the model
those decisions add up to, as `tools/model/` defines it after #134, which applied the owner's agenda answers and
both independent reviews (Codex and Fable). [model-v3.md](model-v3.md) is the change note for that step, and this
document links to it rather than repeating it. **Where this document and `tools/model/` disagree, the model wins**
and the document is the bug.

## The goal (owner, 2026-12-04)

The model, its audit, and the generated outputs and checks have one purpose: **consistency across entities,
with a definition of done that a machine can check.**

- Every entity of a type meets the same expectations as its peers. A new stack, service, interface, port,
  scaffold, lifecycle or tool repo cannot quietly miss something its siblings have.
- Creating something new has two parts:
  - its **workflow skill**, the lifecycle that makes it (for example `make new-stack`);
  - its **scorecard**, a report checking it against every rule its type declares.

  It is **done** only when its scorecard is all green. A gap is either fixed or explicitly waived, with a
  reason and an issue.
- The scorecard is not a separate list of rules. It is the same set of base-class rules (§2) that the contract
  tests and `make conform` enforce, shown per entity (§9).

## How to read this document

- **The model is code, and the only source** (Q4). `tools/model/` (pydantic) holds every type, every entity, the
  selection and answers mapping, and the resolver. `make model` exports it to [`model/`](model/):
  - `model.json`: every entity;
  - `model.schema.json`: its JSON Schema;
  - `types.json`: every class with its fields and base-class rules;
  - `manifests/<profile>.json`: each example setup resolved into the repo it describes.

  `tests/test_model.py` keeps the model whole and the export current. Browse it in the model explorer (#114).
- **What the model generates** (Q4, not built yet): `make dogfood` will write the copier questions, the `_exclude`
  and `_skip_if_exists` lists, the manifest template, the per-layer docs, the catalog and the scorecards from the
  model ([model-v3.md §6](model-v3.md#6-q4-the-generation-plan-not-built-in-this-stream)).
- **v2** means what the template does today; **v3** marks a change. Every change to an adopted decision is in
  §11 and becomes a DECISIONS.md row when its PR lands.
- **Rules are checked one of three ways:** **(D)** declarative, a test over the model or the rendered files;
  **(B)** behavioural, a rendered-project or e2e test that runs the thing; **(R)** reviewed by a person. The
  completion gate for every v3 PR is `make check` plus `make e2e` (AGENTS.md).

## 1. Glossary

**The model's words** are defined once, in [model-v3.md §1](model-v3.md#1-terminology-q5), and every type, field,
id and docstring in `tools/model/` uses each in one meaning only. In short:

- an **interface** is a contract (`rest`, `sql`, `web-app`, `package`) with a **family** and an **audience**;
- a **port** is a stack's meeting with an interface: a **capability** is a port a stack **offers**, a **provider**
  a port it **uses**;
- a port's **binding** is its adapter (hand-declared, or generated from the interface's **contract**);
- a provider talks to a **backend**, whose **source** is a service, a **vendor** (a company's service on a standard
  contract, with a dev **stand-in**), another stack's capability, an **external** API, or local files;
- a **ring** is a hexagonal ring inside a module, a **scaffold** a shape `make module` gives a module;
- a verb's **role** is what it is to its owner (build, publish, smoke, serve, off);
- a **parameter** is a value a repo gives that is not a selection; a **constant** is a fleet-wide value never
  asked;
- a **frontend** is derived only: a capability's **reach** (its audience, plus other stacks' providers that use
  it).

"provide", "consume", "hosted", "binding" as an entity, and "provider" for a company are retired.

**Words outside the model's types:**

| Term           | Means                                                                                                                                       | Not to be confused with   |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------- |
| **template**   | template-core, the one copier template                                                                                                      | a scaffold                |
| **fleet repo** | a repo listed in `fleet.toml`, with the role `template`, `tool` or `generated`                                                              |                           |
| **tool repo**  | a fleet repo other repos pin by exact tag: `devkit-core`, the workflow repos, `config-renovate`                                             |                           |
| **area**       | a top-level directory of the core with a `PURPOSE.md` (`make/`, `tools/`, `docs/`, `data/`, `logs/`)                                        | a layer                   |
| **config dir** | a top-level tool directory the core owns parts of (`.github/`, `.devcontainer/`, `.claude/`)                                                | an area                   |
| **ownership**  | how the template treats a part over time: **owned** (rewritten on every update), **seeded** (written once), **example** (removed by its off verb); a path no entity declares is the **project**'s | a CODEOWNERS owner        |
| **manifest**   | what a selection resolves to; rendered into a repo as the owned `.template/model.json`                                                      | the answers file          |
| **scorecard**  | one row per base-class rule for an entity: pass, fail with a reason, or waived with a reason and an issue                                   |                           |

The glossary and the type list in §2 are hand-kept summaries of `types.json`; generating them into
`docs/template/` with the other Q4 outputs is a follow-up (§13).

## 2. Entities

Every type has a **base class** whose rules every member must meet: a type's rules are its own plus its
ancestors'. The scorecard checks one row per rule, the generators will produce what the rules require, and the
docs render them. **The fields and the exact rules of every type are in [`types.json`](model/types.json)**; this
section says what each type is for and the facts the rules do not carry.

Every entity has an id unique in the whole model, a title, a one-line summary, a status (`supported`,
`planned`, `deferred`, `refused`), a `since` for v3 additions, an `issue` (when not supported, the issue or, failing that, the reason in its
summary), and its
**parts**: the files it brings into a repo, each with its ownership.

The types, in build order (abstract bases in brackets):

| Group                    | Types                                                                                            |
| ------------------------ | ------------------------------------------------------------------------------------------------ |
| contracts                | `Interface` (with the value types `Contract` and `Generator`)                                    |
| fleet values             | `Constant`, `Parameter` (with `Choice`)                                                          |
| layers                   | [`Layer`] `Core`, `Stack`, `Service`                                                             |
| what a stack is          | [`RuntimeUnit`] `PackageKind`                                                                    |
| ports                    | [`Port`] `Capability`, `Provider`; `Backend`                                                     |
| what a stack produces    | [`RuntimeUnit`] `Artifact`, `Workload`; `DevService` (a plain `Entity`)                          |
| code inside a stack      | [`CodeUnit`] `Ring`, `Scaffold`, `Example`                                                       |
| operations               | [`Operation`] `Verb`, `Gate`, `Lifecycle`, `OutOfBand`, `Skill`                                  |
| example setups           | `Profile` (with `Selection` and `StackChoice`)                                                   |
| resolved                 | `Manifest` (with `PathEntry` and `Reach`): an output, not an entity                              |

### 2.1 Layers: core, stack, service

- **Every layer** owns one directory with a `PURPOSE.md` (the core: the root and its areas), a make file that
  appends its verbs (`<l>/layer.mk`; the core: `make/layer.mk`, D149), a docs page `docs/template/<l>.md` with a README
  index line, and one CODEOWNERS line. It writes nothing outside its directory but the parts it declares (B).
- **Isolation** (owner, 2026-12-04; mechanism per briefs/08). Leaf verbs live in their own layer's or port's make
  file. Composite verbs (`setup`, `check`, `lint`, `test`, `audit`, `upgrade`, …) are discovered, not templated:
  they call every `<l>-<verb>` found through `$(wildcard */layer.mk)` and the per-verb `LAYER_*` lists (renamed
  from `STACK_*`). A layer declares what it `exports` (db: `DATABASE_URL`; a python app: `API_URL`, its dev
  server) and `consumes` in `<l>/exports` and `layer.toml`, and the core gives every compose service the exports of
  the layers present (`.exports`, D151), so no layer's files name another. README, AGENTS.md and REPO.md include a
  generated index of the present layers. Contract tests cap the conditionals in shared files and refuse a
  layer's name in another layer's files.
- **Core.** Defines the composite verbs, holds the core gate and the repo's one required check (§2.6), and
  declares its areas and config dirs; nothing undeclared sits at the top level. Project targets live in
  `project.mk`, a seed. Its dev services are `dev` and the on-demand `minio` stand-in (§2.3).
- **Stack.** An independent directory with one language and toolchain: python, web; planned ios, android and
  ansible; `web-next` is **refused** (Q3: SSR becomes `web_serving: ssr` inside web, #39). A supported stack has
  the standard verbs `<s>-setup|check|lint|types|test|fix|audit|upgrade|add`, a gate, a skill `template-<s>`, a
  Renovate manager for its lockfile, at least one package kind, and an example module (B). It declares **every
  interface**: a port, or n/a with a reason (`not_offered`, `not_used`). Planned stacks declare only their
  intended ports (Q11).
- **Service.** Infrastructure the checkout runs, with no toolchain and no gate: `db`, which runs Postgres. It has
  `db/layer.mk` with its own verbs (`db-shell`, `db-dump`, `db-restore`), `db/services.yaml` with its dev service
  and volumes, its `exports`, and docs that start with using it **unbound** (D102: web + db and library + db stay
  valid). A stack reaches it through the `sql` interface; the service, its verbs and `db/` keep the name `db`.
  A vendor's stand-in is not a service. Volumes are **checkout** (removed by `make clean`) or **shared** host
  caches (kept).

### 2.2 Interfaces and contracts

An interface is a contract, independent of either side. Its id is the answers' vocabulary. It has a **family**
(`api`, `library`, `command`, `client-app`, `data`, `messaging`, `commerce`), the directions it allows (offer,
use), an **audience** when it can be offered (person, agent, program), and a structured **contract** where it has
a wire format. The current set is `rest`, `mcp`, `package`, `cli`, `web-app`, `docs-site`, `sql`, `datasets`,
`storage`, `queue`, `schedule`; planned `ios-app`, `android-app`, `email`, `payments`
([model.json](model/model.json)).

- **Contracts** (Q10): format, one generator per language, a fake, a stand-in and env vars. The table is
  [model-v3.md §4](model-v3.md#4-contracts-and-generated-bindings-q10). An offered contract is committed under
  `<s>/contracts/`; an external one under `<s>/contracts/external/`; staleness checks run in the gate.
- **Clients** (web now, iOS and Android planned, native iOS first) are stacks whose package kind offers a
  client-app interface as its own (`web-app`, `ios-app`, `android-app`). `docs-site` is also in the client-app
  family, but python offers it as an optional capability, which does not make python a client. A library and a tool offer `package` (Q9), checked by `python-api-check`.

### 2.3 Ports and backends

- **A port** names one interface that allows its direction, the package kinds that may use it, and its
  **binding**. It is supported only with a binding, which for a provider may be **generated**: a supported
  provider with no hand-declared binding is generated from its interface's contract, and the model refuses it
  unless the contract has a generator for the stack's language. Capabilities are always hand-declared.
  Every port has a skill section and docs, and is proved by at least one example setup (B).
- **Capabilities** (`<s>.cap.<i>`): python's `rest` (FastAPI), `mcp` (FastMCP), `cli` (Typer), `docs-site`
  (Zensical + mike) and `package`; web's `web-app` (React + Vite; nginx in prod). A capability is hosted by a
  workload when served over a network, commits its contract, and has a smoke probe. A **package kind's offers**
  are implied, never chosen (`PackageKind.offers`: a library's `package`, a tool's `cli` and `package`, web's
  `web-app`).
- **Providers** (`<s>.prov.<i>`): python's `sql` (SQLAlchemy + Alembic), `queue` (procrastinate), `schedule`
  (procrastinate periodic tasks), `datasets` (Polars + DuckDB), and the generated `storage` and `rest` (Q2); web's
  generated `rest`. A provider lists its backends, has a fake (its own or its contract's), declares what it `owns`
  in its backend (a field of `Provider`), and names its **module flag** when modules opt in (`DB=1`, `QUEUE=1`, `STORAGE=1`).
- **Backends** have a **source** and a **choice** (the answer value): `postgres-service` (service, `db`),
  `postgres-vendor` (planned), `queue-postgres` (service; requires `sql`), `schedule-queue` (requires `queue`),
  `s3-vendor` (vendor; stand-in `minio`), `data-dir` (local), `rest-own` (stack: python's rest capability),
  `rest-external` (external). A service backend implies its service.
- **Frontends are derived** (Q7): the manifest's `frontends` maps each selected capability to its `Reach`.

**Migrations: the ownership rule, per database.**

- It covers databases whose migrations the template manages; an unbound `db` has no runner, and its schema is the
  project's.
- **The runner is `alembic` or `none`** (6.1). With `alembic`, `python.prov.sql` applies every history, and the
  shared `db-migrate`, `db-revision`, `db-downgrade` and `db-reset` dispatch to it. `none` is for an app that
  brings its own migrations (#81).
- **Each table namespace has exactly one author,** in the runner's format: `python.prov.sql` the app's tables,
  `python.prov.queue` `procrastinate_*` (which is why `queue-postgres` requires `sql`). Autogeneration covers only
  the runner's namespace. One history per author in v3; several are v4 (#128).
- (D) one runner per database, one author per namespace; (B) migrations apply from empty, reset and downgrade
  (L13's e2e).

### 2.4 Package kinds, artifacts, workloads and dev services

| Package kind     | Offers (implied)  | Artifacts                         | Workloads                              | Release           |
| ---------------- | ----------------- | --------------------------------- | -------------------------------------- | ----------------- |
| python `app`     |                   | `python.image`                    | `api`, `worker`                        | GHCR (#17)        |
| python `library` | `package`         | `python.wheel`                    |                                        | PyPI              |
| python `tool`    | `cli`, `package`  | `python.wheel`                    |                                        | a git tag (#68)   |
| web `app`        | `web-app`         | `web.image`                       | `static`                               | GHCR              |

- **Artifact.** Owns one build verb, one publish verb unless local-only, and, for an image, a smoke verb run after
  the build, all by `Verb.role`. v3 publishes the python and web images (F1).
- **Workload.** Runs from an artifact whenever a port it hosts is selected; has a command, a health check when it
  serves a network interface, and a dev form. `api` hosts rest and mcp; `worker` hosts queue and schedule and is
  **switchable** (`python_worker`), which `enqueue-only` turns off; web `static` is nginx with SPA fallback,
  proxying `/api` and `/mcp` only on `rest-own`. **A CLI is the image's entrypoint, not a workload.** An app with
  nothing selected, a CLI-only app and a worker-only app are all valid. One image runs one command per workload.
- **Dev service.** A container in its layer's compose file, named `<l>` or `<l>-<role>`, with a health check and
  declared volumes: `dev` and `minio` (core, `minio` on demand), `python-worker`, `web` (Vite), `db` (Postgres).
  v3 moves `worker` from the root `compose.yaml` to `python/services.yaml` as `python-worker`.

### 2.5 Code inside a stack: rings, scaffolds, example

- **Rings** are ordered; inner rings never import outer ones, and the lint contract (import-linter, eslint-
  boundaries) is rendered from the order (B). `common` declares its own list (#84).
- **Scaffolds** list their rings in order with the optional ones marked, and the interfaces their modules can
  offer and use: python `feature` (domain < ports < application < adapters; ports and adapters optional, #86),
  `cli`, `integration` (uses rest); web `feature` (domain < ports < adapters < ui), `integration`. The same name
  means the same purpose on every stack (R).
- **A module has halves.** `make module NAME=x [KIND=k] [STACK=s]` renders a half in each stack that has the
  scaffold, or only in `s`. Module flags map to providers and are refused unless their provider is selected
  (D108). `module`, `module-remove` and the module lifecycles exist only with a modular kind (`Operation.when`).
- **Example.** Generated from the scaffold, never hand-edited; offers every capability the repo selects (B); owns
  one off verb (`<s>-example-off`, role `off`).
- (B) `test_adds_a_registered_module_that_passes_lint`; (D+B) the scaffolds' rings are declared and rendered,
  including a domain-only module; (B) `test_module_remove_removes_every_half`.

### 2.6 Operations: verb, gate, lifecycle, out-of-band step, skill

- **Verb.** A make target, the only entrypoint (D63). Its class is `layer`, `shared` or `project` (§5.2), it may
  have a **role** for its owner, it has a `## ` description, and it runs in the devcontainer unless declared host.
  A role verb cannot be conditional.
- **Gate** (Q17). A layer's CI: jobs in the repo's one CI workflow, `.github/workflows/ci.yml`, each calling a
  shared workflow by the exact tag that its **`ref` constant** pins (`workflows_ref`, `workflows_web_ref`), and
  each running the make targets in its `runs` list (B). **The repo has one required check, `gate`**: the core gate's aggregator job,
  which needs every selected gate's jobs. `.github/rulesets/main.json` requires `gate` alone, so renaming a job
  never touches live settings; the model refuses a second check. The fleet check (`make fleet-pins`) reads each
  called workflow at its pinned tag and checks its run steps are declared targets.
- **Lifecycle.** A critical action with exact steps, numbered `L<n>[a-z]` where it has a number. All 20 are
  `scripted` today, with verbs and tests; most name a skill, and four (`create-repo`, `upgrade-deps`,
  `develop-locally`, `db.backup`) have none yet. The `checklist` type (steps and a verification, no skill) exists
  for one-offs but has no member. Each lifecycle declares its out-of-band steps, and its parts are the CI
  workflows that run it (`release.yml`, `docs.yml`, `drift.yml`). The numbered ones are L1–L4, L9a–L9d, L11–L14;
  v3 adds the missing lifecycles, and `core.add-module` (L2) and `python.example-off` (L9c) cover every half and
  layer.
- **Out-of-band step.** Where it happens, the exact values, and a check verb where one can exist (the Renovate
  App, PyPI trusted publishers, the Pages source, the settings credential). Setup verbs print what is left and
  point to the doc (9.2).
- **Self-completing updates** (9.6). Each update step is derived or live state; `make update-check` runs in the
  update PR's gate; runtime state is rebuilt by the devcontainer's start. CI converges live state (repo
  settings) with the `template-fleet-settings` GitHub App (F5, Q16); until it exists, the PR fails until
  `make repo-apply` is run.
- **Skill.** Its part is `.claude/skills/<id>/SKILL.md`; its name matches its directory and its description says
  when to use it; every target it mentions exists; it follows the shared section order (R). Evals are v4.

### 2.7 Constants, parameters and tool repos

- **Constant.** A fleet-wide value, never asked or stored (D22), rendered as a `when: false` question of its
  layer; a pinned version names its Renovate datasource. Today: the GitHub owner, the workflow repo and its pins,
  the Renovate repo, `cooldown_days`, the library Pythons and the coverage floor. A test keeps them equal to the
  copier files until those are generated.
- **Parameter.** A value a repo gives that is not a selection (`project_name`, `description`, `package_name`,
  `python_version`, `web_serving`), with a pattern, a default or choices; asked only when its layer (and kind) is
  selected and there is a real choice. `web_serving` has `static` (supported) and `ssr` (deferred, Q3).
- **Tool repo.** Exact `vX.Y.Z` tags, a Renovate manager wherever it is pinned, exemption from the cooldown, and a
  fleet row with releases through F1. The model pins `workflows-python` (`workflows_ref`) and web's
  `workflows_web_ref` today; v3 replaces both with one `Richard-Lynch/workflows` repo, created when phase 5 starts
  (§7, Q21).

### 2.8 Selection and profile

- **Selection** is the one input: per-repo parameters; per stack a `StackChoice` (its kind, the capabilities it
  offers beyond the kind's, the providers it uses with the backend chosen for each, the switchable workloads it
  turns off, and the example toggle); and the services selected unbound. `canonical.py` rejects a selection that
  isn't canonical before anything runs, and `resolve` turns a canonical one into a `Manifest` (layers, ports,
  backends, frontends, workloads, artifacts, dev services, gates, lifecycles, skills, verbs and every path with
  its owner and ownership). Nothing raises; problems are returned.
- **Profile.** An example setup: a selection with its purpose, how it differs from its neighbours, and a real or
  target repo (§8).

## 3. Relationships

Every reference is stored once, child to parent (Q12); the inverse is computed.

| Relation         | From → to                                       | Cardinality                          | Stored on                         | Enforced                   |
| ---------------- | ----------------------------------------------- | ------------------------------------ | --------------------------------- | -------------------------- |
| offers / uses    | port → stack, interface                         | one per (stack, direction, interface) | `Port.stack`, `Port.interface`    | model build                |
| exhaustive       | supported stack → every interface               | a port, or n/a with a reason         | `not_offered`, `not_used`         | model build                |
| allowed kinds    | port → package kinds                            | empty means every kind               | `Port.kinds`                      | model build + validator    |
| implied offers   | package kind → interfaces                       | many                                 | `PackageKind.offers`              | model build                |
| backed by        | provider → backends                             | ≥ 1 when supported; one chosen       | `Provider.backends`               | (D)                        |
| requires         | backend → service, capability, interfaces       | as declared                          | `Backend.service/capability/requires` | resolver + (D)         |
| stand-in         | contract → dev service                          | 0..1                                 | `Contract.stand_in`               | (D)                        |
| runner / author  | provider → database, table namespace            | 0..1 runner; 1 author per namespace  | `Provider.owns`                   | (D) + (B) L13              |
| hosts            | workload → ports                                | ≥ 1                                  | `Workload.hosts`                  | (D) + (B) smoke            |
| runs from        | workload → artifact                             | 1                                    | `Workload.artifact`               | (D)                        |
| produces         | package kind → artifacts                        | ≥ 1                                  | `PackageKind.artifacts`           | (D)                        |
| role             | verb → owner                                    | one build, publish, smoke, off each  | `Verb.owner`, `Verb.role`         | model build                |
| in compose       | dev service → layer                             | many                                 | `DevService.layer`                | (D)                        |
| rings            | scaffold → rings                                | ordered; optional marked             | `Scaffold.rings`                  | (D+B)                      |
| module flag      | provider → flag                                 | 0..1                                 | `Provider.module_flag`            | validator + (D)            |
| gated by         | gate → layer, ref constant, verbs               | one gate per layer; one `check`      | `Gate.layer/ref/runs/check`       | model build + fleet (B)    |
| driven by        | lifecycle → verbs, skill, out-of-band steps     | scripted: ≥ 1 verb; a skill if named | the lifecycle                     | (D)                        |
| when             | operation → selector                            | 0..many                              | `Operation.when`                  | model build                |
| has part         | entity → part                                   | many; one owner per path             | `Entity.parts`                    | overlap check + `conform`  |
| pins             | repo → tool repo                                | exact tag                            | constants + Renovate managers     | (D) + `fleet-pins`         |

## 4. Where things live (v3)

```
tools/model/                                              the model: the only source (template-core only)
  data/                                                   the entities, one file per layer
  answers.py canonical.py resolve.py                      answers <-> selection, checks, the resolver
template/
  copier.yml copier.core.yml                              questions (generated from the model, Q4)
  Makefile project.mk compose.yaml renovate.json5 …       core root files (project.mk is a seed)
  make/ tools/ docs/ data/ logs/                          areas
  .github/workflows/ci.yml  .github/rulesets/main.json    the one CI workflow and its one required check
  .devcontainer/ .claude/                                 config dirs
  .template/model.json.jinja                              the manifest (§9), owned
  python/  copier.python.yml layer.mk services.yaml       stack
           db.mk queue.mk storage.mk                      providers' make files (sql's is db.mk; storage's is generated)
           contracts/                                     offered contracts (openapi.json, mcp-tools.json)
           scaffold/{feature,cli,integration}/            scaffolds
  web/     copier.web.yml layer.mk services.yaml scaffold/{feature,integration}/  (contracts/external/ only with rest-external)
  db/      layer.mk services.yaml .env.example            the service: no questions, no gate
```

Interfaces have no directory. `queue`'s backend lives in db's Postgres as the procrastinate tables. The MinIO
stand-in belongs to the S3 contract, so it sits in the core's compose, run on demand. `layer.toml` and
`lifecycles.toml` are not repo parts: they are generated from the model for what still reads them, and dropped
once nothing does (Q4).

## 5. Naming

Paths and identifiers derive from names; semantics come from the model. The deriving lives in `tools/model/` and
reaches generated repos through the manifest, which dk only reads (`dk conform`, `dk scorecard`).

### 5.1 Ids, paths and keys

| Thing        | Name                                                                                                                       |
| ------------ | -------------------------------------------------------------------------------------------------------------------------- |
| entity ids   | unique in the whole model; scoped by layer: `python.cap.rest`, `python.prov.sql`, `core.gate`, `db.postgres`, `python.app` |
| layer        | `<l>/`, `<l>/layer.mk`, `copier.<l>.yml` (when it asks), `docs/template/<l>.md`, skill `template-<l>`, `dk <l> <verb>`     |
| port         | make file `<s>/<i>.mk` when it has verbs, skill `template-<s>-<i>`; the `sql` provider keeps `python/db.mk` and `template-python-db` (v3: `template-db-migrations` → `template-python-db`) |
| dev services | in their layer's compose file, named `<l>` or `<l>-<role>` (`python-worker`); the core's by role (`dev`, `minio`)           |
| volumes      | checkout `<l>-<purpose>` (compose prefixes the checkout); shared caches `<tool>-cache` / `<tool>-store` (external)          |
| CI           | `.github/workflows/ci.yml` (every gate's jobs and `gate`); ruleset `.github/rulesets/main.json` requires `gate`             |
| answer keys  | §6                                                                                                                         |
| constants    | `when: false` questions: `workflows_ref`, `workflows_web_ref`, `cooldown_days`, `coverage_floor`, …                        |

### 5.2 Verbs

There are three classes of verb (`Verb.cls`), plus roles:

1. **Layer verbs: `<l>-<verb>`.** The standard verbs every stack has (`setup`, `check`, `lint`, `types`, `test`,
   `fix`, `audit`, `upgrade`, `add`); the owner's role verbs (`python-build`, `python-build-image`,
   `python-publish`, `python-smoke`, `python-serve`, `<s>-example-off`); and declared ones (`python-api-check`,
   `python-contract`, `python-clients`, `python-docs*`, `python-test-on`, `python-test-live`,
   `python-worker-ping`, `web-contract`, `db-shell`, `db-dump`, `db-restore`). v3 renames python's unprefixed
   verbs (`serve`, `smoke`, `build`, `example-off`, `test-on`, `test-live`, `api-check`, `docs-deploy`,
   `worker-ping`) with the `python-` prefix, and `deps`/`deps-sync` to `module-deps`/`module-deps-sync` (9.4);
   `Verb.v2_name` records each.
2. **Shared verbs.** Core verbs that dispatch to every layer that has the verb (`setup`, `check`, `lint`, `fix`,
   `test`, `audit`, `upgrade`, `module`, `module-remove`, `urls`, `clean`, `update`, `scorecard`, `conform`,
   `update-check`, …), and the runner's `db-migrate`, `db-revision`, `db-downgrade` and `db-reset`, which always
   reach the one provider that may write.
3. **Project targets.** Anything in `project.mk`. Not checked.

**Renames are breaking.** Every v3 rename changes docs, skills, lifecycles and CI at once, inside one major
release, with no aliases; the CHANGELOG lists each. Known naming gaps (`web-contract` vs `python-clients`; the
`db-*` prefix naming two owners) are in [model-v3.md §9](model-v3.md#9-known-gaps-for-issues).

## 6. Answers in v3, and how a v2 repo upgrades

A repo's answers are one **selection**, stored as flat copier keys. The keys, their order and the "ask only for a
real choice" rules are in [model-v3.md §5](model-v3.md#5-answers-q8):

- parameters (`project_name`, `description`, `package_name`, `python_version`, `web_serving`) and `stacks`;
- per stack: `<s>_kind`, `<s>_offers`, `<s>_uses`, `<s>_<interface>_backend` (today only
  `web_rest_backend: own | external`), `<s>_<workload>` (`python_worker`), `<s>_example`;
- `services` last: infrastructure nothing uses.

`answers.py` maps the flat keys to and from the selection (`to_answers`, `from_answers`), lossless or rejected,
and every profile round-trips. Fleet values are constants, never answers.

**Upgrading a v2 repo.**

- **The command** is `make update VERSION=<v>` (Q14); a bare major such as `v3` resolves to its latest release.
- **The mapping.** `upgrade_v2` and its table `V2_KEYS` map every v2 question to v3 (model-v3.md §5 has the
  table); a test checks it covers every v2 question.
- **The bootstrap** (spike #121, Q15). Copier exposes the previous answers during `copier update`, so v3's
  `copier.yml` gives each new key a Jinja default computed from the old keys, read as `_external_data.old.<key>`
  (`V3_DEFAULTS`). A v2 repo's own `make update VERSION=v3` therefore upgrades it with no v2 release. On a fresh
  copy `old` is empty and the defaults fall back to v3's own. Tests check the defaults equal `upgrade_v2` on the
  v2 rows and the fresh defaults on a fresh copy.
- **Moved and retired values.** Copier drops a stored value that is no longer a choice, so a **moved** value
  comes through `_external_data.old` (v2's `stacks: [python, db]` becomes `python_uses: [sql]` for a python app,
  else `services: [db]`), and a **retired** choice gets an `_external_data` validator that stops the update and
  names the owned removal target.
- **Renovate skips majors of template-core**, because a Renovate copier PR would re-ask the new questions with
  their defaults; it still opens v3.x minors and patches.
- **Tested.** For every profile that existed in v2, a rendered-update test renders v2.x, upgrades it, and compares
  it with a fresh v3 render, including edited seeds, examples turned off, and a failed render rolled back with
  `git restore`. Nothing may be lost.
- **Fleet.** F2 runs the upgrade repo by repo (the `fleet-propagate` skill); the pilot goes first.

## 7. Recategorisations (v2 → v3)

1. **Workflows.** v2: workflows-python runs the core's gate, drift, docs, build and the image cache; workflows-web
   runs web's gate; the runner action exists twice. v3: one `Richard-Lynch/workflows` repo, seeded from
   workflows-python's history and tags with workflows-web folded in, first tag v4.0.0, created when phase 5
   starts (Q21). Not a rename, because Actions does not follow redirects for `uses:`. The old repos are archived
   once `make fleet-pins` shows nothing calls them.
2. **CI.** v2: a caller workflow and a ruleset per stack. v3: one `ci.yml`, one required
   check `gate` in `main.json` (Q17).
3. **Queue and worker.** v2: `worker` is an interface, requires db, and its dev service sits in the root compose.
   v3: `queue` is an interface python uses, on `queue-postgres`; `worker` is a switchable workload with its dev
   service in `python/services.yaml`.
4. **db.** v2: called a stack (D106), its python side spread across `{% if %}` blocks, `db-*` in python's
   `stack.mk`. v3: `db` is a service layer with `db/layer.mk` and verbs; python reaches it through the `sql`
   interface, and `python.prov.sql` is the runner.
5. **Options and roles.** v2's `features: [data]` and `has_docs` become the `datasets` provider and the
   `docs-site` capability; the proposed client role became "a package kind that offers a client-app interface".
6. **Bindings and frontends.** v2's (and revision 2's) separate binding entities are a port's `binding` field
   (Q6); frontends are derived (Q7).
7. **Core.** v2: implicit. v3: declared in the model, with its areas, config dirs, constants and the core gate.
8. **Modules.** Scaffolds declared per stack, with rings and what they offer and use; halves and flags explicit;
   one L2.
9. **Names and words.** §1 and §5.

## 8. The catalog of profiles

### 8.1 Shape

A profile is a selection with `purpose`, `differs`, `real_repo` or `target_repo`, `status`, `issue` and `e2e`. The
data is `tools/model/data/catalog.py`; `make model` writes each profile's manifest to
[`model/manifests/`](model/manifests/).

### 8.2 Maintenance

- **Statuses** (12.2): `supported | planned | deferred | refused`; `planned` needs an issue and `deferred` a
  reason. The e2e and coverage requirements apply only to `supported` profiles.
- **Valid:** every `supported` profile resolves with no problems and renders (D); `e2e` profiles pass the gate in
  `make e2e` (B). This is separate from the pairwise tier, which skips the project lint.
- **Covered:** every supported interface, port, backend, package kind, workload and scaffold appears in at least
  one supported profile (D; not yet checked, model-v3.md §9).
- **Honest:** every `refused` profile is refused with its reason, and every `planned` profile names an open
  issue. The principle: **support any combination that is physically possible and reasonable**.
- **Matching** (12.1): a profile's own answers must hold in the repo (scalars equal, lists a subset); specificity
  is the number of values it lists; ties are a catalog error; a repo that matches nothing is `custom`.
- **Docs:** generated from the profiles and their manifests, with the explorer (#114); every repo links to it.

### 8.3 The profiles

| Group     | Profiles (real or target repo; e2e marked)                                                                         |
| --------- | ------------------------------------------------------------------------------------------------------------------ |
| bare      | `bare` (config-renovate)                                                                                           |
| libraries | `library` (devkit-core until #68; e2e), `library-docs` (agent-sessions), `library-db`, `api-client`                |
| tools     | `cli-tool` (target: devkit-core)                                                                                   |
| apps      | `empty-app`, `cli-app`, `rest-app`, `mcp-app`, `app-default` (e2e), `data-app`, `crud-app`, `storage-app`          |
| jobs      | `jobs-app`, `enqueue-only`, `worker-app`, `scheduled-worker`                                                       |
| services  | `db-only` (e2e)                                                                                                    |
| web       | `spa`, `static-site`, `web-db`, `full-stack` (e2e), `full-stack-db` (app-any-deck), `ui-on-vendor-plus-mcp`        |
| deferred  | `ssr-app` (web with `web_serving: ssr`, Q3)                                                                        |
| planned   | `ios-client`, `android-client`, `ansible-role` (target: ansible-mac)                                               |

`library-db` and `web-db` keep an unbound db with no runner; in `web-db` the browser never connects to it.
app-generic-mcp adopts only once the template is stable (Q22): until then, the e2e profiles and app-any-deck
prove its v3 items (Q22 names `mcp-app` and `crud-app`, which the model does not yet mark e2e; §13).

## 9. Enforcement

- **In template-core:** `tests/test_model.py` keeps the model whole and its export current; the base-class rules
  become (D) checks (about a hundred are declared but not yet checked, model-v3.md §9); the rendered and e2e tests
  hold the (B) checks. The gate is `make check` plus `make e2e`.
- **The manifest** (12.3a, Q4). `make dogfood` writes `template/.template/model.json.jinja` from the model, every
  entity and path behind the same conditions as the copier excludes; copier renders the repo's owned
  `.template/model.json`. The proof renders each supported profile and compares it with `resolve()`. A generated
  repo never regenerates it; `make update` brings a new one.
- **`make conform`** (`dk conform`, in the core gate) checks a generated repo against its manifest: each owned
  part present, verbs as declared, the CI workflow and `main.json` as declared, each selected port's parts
  present. Project files and targets are ignored. This absorbs **#26**; hand edits to owned files stay
  `make drift`'s job.
- **Across the fleet.** `make fleet-pins` checks every workflow call against its pin and run lines (§2.6).
- **Scorecards.** `make scorecard [TYPE=<type>] [NAME=<name>]` (`dk scorecard`, reading the manifest and the
  exported rules) prints one row per rule: pass, fail with the reason, or waived with its reason and issue. The
  contract tests fail on any unwaived failure. Every `new-*` lifecycle ends with the scorecard. `make dogfood`
  writes `docs/template/scorecards.md`; generated repos get the same report through `make conform`.
- **Generators.** `make new-stack NAME=`, `make new-service NAME=`, `make new-port STACK= INTERFACE=` and
  `make new-scaffold STACK= SCAFFOLD=` (names to confirm when built; revision 3 had `new-binding` and `new-kind`) add the entity to the model with every derived part as a stub, so
  `make check` passes before any real code exists. A lifecycle for them is added with them.
- **CI/CD enforces everything mechanical:** drift, staleness, bad config and Renovate update completeness; lint
  enforces structure where it can (8.4).

## 10. Order of work

v3 is the model and correctness, plus building and publishing the python and web images (F1). Environments,
secrets and running deploys are v4, with slots reserved in v3 for deploy targets, vendor backends and several
migration histories (1.2). Anything that renames or re-keys goes in v3; only additive things wait for v4.
Isolation comes first because every later PR builds on it (briefs/08). The GitHub milestones follow these phases
(Q24): v2.0.x maintenance, v3 design (phase 0), v3.0 phases 1–7, v3 rollout (phase 8), post-v3 (#111, #115 and
the rest of #116, Q20), v4, backlog. The v3 phase issues are cut after the model review (Q18).

| Phase | What                                    | Covers                                                                                                                                                                                                                                                                                                                       |
| ----- | --------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 0     | v3 design (land #96)                    | The model simplification applying Q4–Q12 to `tools/model/`, then independent Codex and Fable reviews, then the §1–§11 rewrite (Q13, Q18); the bootstrap spike (Q15); changelog fragments for template-core (#117, Q19); the `template-fleet-settings` App (owner); the issue decomposition.                         |
| 1     | Isolation (briefs/08)                   | `layer.mk` for every layer including services, `<s>/<i>.mk` per port with verbs; `STACK_*` → `LAYER_*`; `exports`-driven wiring (no layer names another); per-layer docs and the generated index; the conditional ceilings and cross-layer name checks, in tests and lint.                                                        |
| 2     | The model in the template               | `tools/model/` as the one source, with `make dogfood` generating the questions, exclude lists, manifest, docs, catalog and scorecards (Q4); the `package` interface (Q9); the glossary in `docs/template/`; the §5 renames; contract tests from the base-class rules with their fixes (#84, #86, dev-service locations, lifecycle merges, the `gate` aggregator check, Q17); scorecards and waivers.                         |
| 3     | Answers and upgrade                     | The selection as copier questions; derived `api`; workloads; CLI-only, worker-only and empty apps; `upgrade_v2`, `V3_DEFAULTS` and the upgrade command; the Renovate major rule; per-profile upgrade tests.                                                                                                                          |
| 4     | Ports, bindings and contracts           | `queue` on `queue-postgres`; `schedule` on `schedule-queue` (F2); web's rest provider with `web_rest_backend: own|external` (formerly `web_api`), with the committed contract, generated types, client and zod, and staleness checks (topic 4); the migrations runner `alembic|none` (#81); service verbs, wiring and docs including `db-dump`/`db-restore` (topic 5); generated provider bindings from a structured contract, hand-declared where generation is not possible (Q10), proved on web × rest, then storage, then python's REST client (Q2); vendor storage (`s3-vendor`): the S3 API, MinIO stand-in, adapter, fake and declared secret (F4); the `tool` package kind (#68). |
| 5     | Build, ship and CI                      | The `workflows` repo, created when this phase starts (Q21), and the caller move; python and web images built and published to GHCR (#17); static serving: nginx, `web_serving`, `web-smoke` and a full-stack smoke (#85).                                                                                                                                         |
| 6     | Operations (topic 9)                    | Skill criteria on the scorecard; `out_of_band` steps with guided setup; every missing lifecycle; `module-deps`; the peer gaps (web `integration`, `web-test-live`, the `template-python` skill); self-completing updates and `make update-check`; CI converging live state with the `template-fleet-settings` App (Q16); generators; `make conform` (#26); the fleet run-line check; SECURITY.md and the licence question (#20). |
| 7     | Friction (11.1 = b)                     | All of it: #84 and #86 (phase 2), #81 (phase 4), #77 (phase 6), #80 (a devkit-core release the v3 smoke needs), #82 (`startup()` and `instructions` on the owned `Module`), #83 (the web module contract for an app shell; see §12.8, Q1), #99 (PyPI pending publishers, an out-of-band step) and #104 (`devcontainer-lock.json` left uncommitted).                                                                         |
| 8     | v3 rollout                              | The catalog docs and coverage checks; e2e profiles proving the items app-generic-mcp would have (Q22); v3.0.0; the pilot (app-any-deck), then the fleet with the `fleet-propagate` skill. app-generic-mcp (#37) adopts only once the template is stable (v3 or v4).                                                                                                                   |

## 11. Decisions this supersedes or extends

Each becomes a new DECISIONS.md row when its PR lands.

| Adopted                                       | Change                                                                                                            |
| --------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| D106 (db is a stack)                          | `db` is a **service** with `layer.mk` and verbs; python reaches it through the `sql` interface, and `python.prov.sql` is the runner |
| D92 (one caller and ruleset per stack)        | one `ci.yml` per repo; each layer's gate is jobs in it; one required check, `gate`, in `main.json` (Q17)          |
| D137 (workflows-web)                          | one `workflows` repo (Q21)                                                                                        |
| D63 (make is the entrypoint)                  | unchanged; the generators, `dk conform`, `dk scorecard` and the upgrade are behind `make`                         |
| D120 (module kinds)                           | scaffolds declare rings and what they offer and use, per stack; halves and `STACK=` explicit                      |
| D110, D111 (worker is an interface; needs db) | `queue` is an interface python uses, on `queue-postgres` (requires `sql`); `worker` is a switchable workload; module jobs take `QUEUE=1` |
| D134 (web proxies to `dev:8000`)              | the proxy exists only when `web_rest_backend` is `own`                                                            |
| D86 (four module layers)                      | the rings stay; `ports` and `adapters` are optional per scaffold (#86)                                            |
| D131 (the `cli` module kind)                  | kept as a scaffold; what each scaffold offers is declared                                                         |
| D108 (per-module db option)                   | kept; module flags belong to providers (`DB=1`, `QUEUE=1`, `STORAGE=1`)                                           |
| D102 (web + db, library + db)                 | kept: unbound services are first-class                                                                            |
| D20 (the `data` option), `has_docs`           | the `datasets` provider and the `docs-site` capability                                                            |
| D22 (fleet-wide values are constants)         | kept; constants are entities in the model, rendered as `when: false` questions                                    |
| D23 (no `_migrations`)                        | kept; the upgrade is `make update VERSION=<v>` with `V3_DEFAULTS` reading `_external_data.old`, and Renovate skips template-core majors |
| (the proposed client role, 3.1)               | a client is a package kind that offers a client-app interface                                                     |
| (no scheduling)                               | `schedule` is an interface with backend `schedule-queue` (F2)                                                     |
| (migrations always Alembic)                   | the runner is `alembic` or `none` (6.1, #81)                                                                      |
| (images built, not published)                 | v3 publishes the python and web images to GHCR (#17)                                                              |
| (target names, `stack.mk`, answer keys)       | renamed per §5 and §6, breaking, in v3.0.0                                                                        |

## 12. Decision log

The decisions behind §1–§11, by date. Brief numbers (2.1, 8.5) refer to [briefs/](briefs/); F-numbers are the
follow-ups on the decision board. Where a later entry changed an earlier one, the later entry is the one in force,
and §1–§11 state it.

### 12.1 Codex review, 2026-12-04

| #   | Finding                                                                                    | Resolution                                                                                    |
| --- | ------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------- |
| 1   | One owner per store contradicts procrastinate sharing db's Postgres                        | one runner per database, one author per table namespace (§2.3)                                |
| 2   | `conform` has no source of truth in rendered repos                                         | the owned `.template/model.json` manifest (§9)                                                |
| 3   | v2→v3 answer changes would be silently lost by Renovate copier PRs                         | Renovate skips majors; the upgrade command; upgrade tests (§6)                                   |
| 4   | web + db and library + db are valid today (D102)                                           | unbound services are supported (§2.1)                                                         |
| 5   | "Process" conflates dev containers, prod workloads and artifacts                           | separate entities with declared links (§2.4)                                                  |
| 6   | Binding verbs collide when two stacks bind one service; `example-off` missing for libraries | shared runner verbs; verbs carry a `when`; binding verbs later folded into layer verbs (§5.2)                           |
| 7   | Modules aren't uniform across stacks                                                       | scaffolds declared per stack; "same name, same purpose" is (R) (§2.5)                             |
| 8   | Not every top-level dir is an area or layer; some invariants aren't machine-checkable      | config dirs and project paths; rules marked D/B/R (§2.1)                                      |
| 9   | Gate shapes differ; the core uses `main.json`; L10 has no skill                            | set equality (later one `gate` check, Q17); checklist lifecycles (§2.6)                                   |
| 10  | Catalog coverage vs planned statuses; pairwise isn't proof; matching undefined             | coverage over implemented values; full lint per profile; matching rule (§8.2)                 |
| 11  | Missing: seeds, module flags, caches vs checkout volumes, dev wiring, project targets      | ownership, volume kinds, exports, module flags, project targets (§1, §2)                      |
| 12  | db has no `copier.db.yml`; "derived from name" overclaims; queue diagram inconsistent      | `copier.<l>.yml` only with questions; paths derive, semantics are declared (§2.1, §5)         |
| 13  | Supersedes D63/D92/D106/D120 silently; the gate is `make check` + `make e2e`               | §11 and "How to read"                                                                         |

### 12.2 Owner, 2026-12-04 (after the matrix review)

- The next release is **v3.0.0**; the v2 defects in matrix-review.md P1–P8 are fixed in v3, not patched in v2.
- **Support any combination that is physically possible and reasonable.**
- **Isolation** of layers, bindings and modules, enforced by contract tests (mechanism: §12.3, topic 8).
- Web on a third-party API is supported, with or without a python app; no proxy without one.
- Interface-aware docs, help and smoke checks; a prominent catalog link in every repo.
- A service with no binding is first-class. CLI-only, worker-only and other reasonable apps are supported.
- SSR is deferred until after `static`.
- Skills are consistent, measured, validated and enforced, and on the scorecard.

### 12.3 Owner on the v3 briefs, 2026-12-08

Taken on the decision board (artifact X15FYFs2guLtJGaRbUvGco).

- **Standing principles:** single source of truth (2.1); CI/CD enforces everything mechanical (4.4, 9.6) and
  lint enforces structure where it can (8.4); prove every interface with at least one real example (7.1); setup
  is guided (9.2); lifecycle docs and the catalog stay current (4.1); one upgrade command for every version (12.4).
- **Scope (1):** option a plus building and publishing images (#17, 1.1 = c with 5.2 = b); slots reserved for
  deploy targets, vendor backends and several migration histories (1.2); #68 and #20 in v3 (1.3).
- **Answers (2):** `api` derived (2.1); `queue_backend` an answer (2.2); an app with nothing allowed (2.3 = b);
  one image, one command per workload (2.5); a capability with no binding stack is provisioning only (2.6);
  scheduling (2.4) is answered by F2 = c.
- **Clients (3):** a role on stacks (3.1), since restated by §12.6; iOS and Android listed as planned (3.2); native
  iOS (Swift) first, answered by comment (3.3).
- **Contracts (4):** `web_api: none|own|external`, a committed contract, generated types plus client plus zod,
  staleness checks (4.1–4.4).
- **Services and deploy (5):** service verbs, wiring and docs, including `db-dump` and `db-restore` (5.1, 5.3);
  v3 pushes images, environments wait for v4 (5.2 = b).
- **Migrations (6):** runner `alembic` or `none` (6.1); several histories wait for v4 (6.2).
- **External backends (7):** v3 builds one vendor backend to prove the shape (7.1 = b); storage first (7.2).
- **Isolation (8):** all four a (8.1–8.4), plus lint enforcement, and services get `layer.mk` (8.5 = yes).
- **Skills and lifecycles (9):** the skill criteria, evals in v4; `out_of_band` steps with guided setup; all
  missing lifecycles; `module-deps`; peer gaps closed in v3; self-completing updates; live state fails the PR
  until applied (9.6 = a).
- **Static serving (10):** nginx, `web-smoke` plus a full-stack smoke, `web_serving` an answer.
- **Friction (11):** all of it in v3, including #83 (11.1 = b), which overtakes 11.2 (a design note for #83);
  what is left of it is §12.8, Q1.
- **Mechanics (12):** matching and statuses accepted (12.1, 12.2); the manifest by dogfood (12.3a); the bootstrap
  decided by a spike, under the one-command rule (12.4).

### 12.4 Follow-ups, 2026-12-09

- **F1:** the line holds: v3 = model and correctness plus building and publishing the python and web images.
- **F2 = c:** `schedule` is its own interface; in v3 its only backend is the queue; `standalone` later.
- **F3, F7, F8:** the explanations were clear; the decisions stand.
- **F4 = storage:** v3 builds vendor storage (S3 API, MinIO stand-in, adapter, fake, declared secret).
- **F5 = a:** CI converges repo settings with a dedicated credential. Which credential is §12.8, Q16.
- **F6:** the owner asked for a plainer explanation; it is §12.8, Q1.

### 12.5 Bindings both ways, base classes, type hierarchy, 2026-12-09

From the owner's review of the v3 matrix page (artifact QWM4FNFwo5czDCNSEGcxu5), reviewed by Fable.

- A binding is a stack's implementation of a contract in one of two directions; interfaces get bindings too.
- Bindings are exhaustive: every stack × interface pair is declared (bound, planned, or n/a with a reason).
- Every type has a base class whose rules the scorecard enforces, the generators produce and the docs render.
- The type hierarchy in §2.
- Corrections: library + db stays unbound with no runner; `web-db` stays supported; a CLI is the image's
  entrypoint, not a workload; a vendor's dev stand-in is a dev service, not a service layer.
- Its three open questions are §12.8, Q2, Q3 and Q17.

### 12.6 The model as code, 2026-12-09

The owner restructured the types, and the model became `tools/model/`. The agenda answers (§12.8) later refined
this vocabulary:
interfaces for every contract including client apps and data and messaging; ports (capabilities and providers)
with exhaustive n/a; capability and provider bindings; backends and frontends; the docs option as the
`docs-site` capability, the data option as the `datasets` provider, the client role as "provides a client-app
interface", module flags mapped to providers, workloads hosting bindings with `api` derived; and the selection as
the one input. Browse it in the model explorer (artifact YPXEUMLRQc4yraCBGf4erg); publishing the explorer with the
template's docs is #114.

### 12.7 Owner, 2026-12-09 to 2026-12-13

- **`service` stays a layer type** ("keep"; §12.6's first question).
- **`frontend`:** "explore both"; answered by §12.8, Q7.
- **Selection → copier questions:** "you tell me"; answered by §12.8, Q8.
- **A simpler, more integrated model,** reviewed by Codex and Fable; the explorer's library setup looked thin
  (§12.8, Q18).
- **The upgrade command:** the owner wrote it as `make update v3`, passing the version as an argument so a repo
  can move to any version (§12.8, Q14).
- **F5:** reuse an existing admin token if one fits (§12.8, Q16).
- **app-generic-mcp** adopts only once the template is stable, v3 or v4 (2026-12-13).
- **web-next is deferred**; its learnings are on #39 (2026-12-13). Q3 later dropped it as a separate stack.

### 12.8 The v3 decision agenda, 2026-12-13

The owner answered every question on the agenda. Each took the recommendation unless the answer below says
otherwise. "Fable n" is finding n of Fable's model review of 2026-12-09.

**A. Scope and behaviour**

1. **Q1 = a (#83, F6, 11.2).** A design note first, then the build, both in v3.0.0. The note says what an app
   shell is, how modules share a client, and which boundary rules change, written against app-any-deck's web and
   app-generic-mcp's code.
2. **Q2 = a (not the recommendation).** Python gets a `rest` provider in v3: a client generated from another
   team's committed OpenAPI, through Q10's generated adapters.
3. **Q3 = b, deferred (not the recommendation).** SSR becomes a `web_serving: ssr` value of web, tracked on an
   enhancement issue. web-next as a separate stack is dropped.

**B. Model shape**

4. **Q4 = a.** `tools/model/` is the only source. `make dogfood` generates `copier.<s>.yml`, the `_exclude` and
   `_skip_if_exists` lists, the manifest template, `docs/template/*.md`, the catalog and the scorecards;
   `layer.toml` and `lifecycles.toml` are generated from it or dropped. dk only reads the manifest in generated
   repos (`conform`, `scorecard`); no dk command derives names any more.
5. **Q5 = b (not the recommendation).** Keep **capability** and **provider** as the names of the two port
   directions. The hosted-service sense of "provider" (briefs/07, F4) becomes **vendor**. The owner asked that
   the naming be fully consistent and logical throughout.
6. **Q6 = a.** One entity per port, with the adapter fields on it (nullable while planned). "Binding" stays as the
   word for a port's adapter, not a separate collection.
7. **Q7 = a.** `frontend` is derived: a capability's frontends are the other stacks' providers that point at it,
   plus an audience from the interface kind. `Backend` stays the only declared counterpart. The simplification
   stream builds both shapes and compares the manifests ("explore both").
8. **Q8 = a.** Questions generated from the model, in the order given in §6; the answers file holds flat keys
   mapped to and from the selection by one table-tested function.
9. **Q9 = a.** A `package` interface: an importable API with a declared public surface, provided by libraries and
   tools, checked by `python-api-check`; `docs-site` is a second capability.
10. **Q10 = a, plus hand-declared adapters (amended).** Consume-side adapters are generated from a structured
    `Contract` on the interface (format, a generator per language, fake, stand-in, env vars) where a generator
    exists, and hand-declared where generating is not possible (db's domain half, queue, schedule). Capabilities
    stay declared. Proved on web × rest first, then storage.
11. **Q11 = a.** Exhaustiveness applies to supported stacks only; planned stacks declare their intended ports, and
    `mcp` loses its consume direction.
12. **Q12 = a.** Fable 4, 6 and 7 as one cleanup batch, done by the simplification stream with Q6 and Q7.
13. **Q13 = a.** §1–§11 are rewritten to the model after Q4–Q8 (and after the review, Q18); the decision log stays
    the dated record. The glossary and type sections should be generated from `types.json` where possible.

**C. Mechanics**

14. **Q14 = a.** `make update VERSION=<v>`; a bare major resolves to its latest release, and an exact tag works.
15. **Q15 = a.** Run the bootstrap spike now, beside the model work. If copier cannot see the old answers, a v2.0.6
    patch ships the generic `make update VERSION=` (calling `dk answers upgrade` when one exists).
16. **Q16 = a.** A new GitHub App, `template-fleet-settings`, made with the owner's existing GitHub App tooling
    (its key straight into 1Password), with administration write and contents read, installed on the fleet
    repos. One scheduled workflow converges every repo. The owner creates and installs it.
17. **Q17 = a.** One aggregator job, `gate`, per gate: it needs every other job and is the only required check.
18. **Q18 = a.** The simplification stream applies Q4–Q12 to `tools/model/`; Codex and Fable review the result
    independently; then §1–§11 are rewritten, #96 merges, and v3 is cut into issues.

**D. Sequencing and roadmap**

19. **Q19 = a.** Changelog fragments and one release PR (#117) for template-core's own repo, before phase 1;
    templating it for generated repos waits for #111.
20. **Q20 = a.** #111 and #115 stay post-v3. #116's core is absorbed by Q17, and its REPO.md listing comes from the
    manifest; the remainder stays post-v3.
21. **Q21 = a.** The repo is `Richard-Lynch/workflows`, created when phase 5 starts, after the gate shape (Q17).
22. **Q22 = a.** app-generic-mcp's v3 items (#80, #81, #82) are proved by the e2e profiles (`mcp-app`,
    `crud-app`) and app-any-deck; the catalog shows app-generic-mcp as `mcp-app`'s real repo, adopting at
    stable.
23. **Q23 = a (#119).** Projects narrow `api-check` with `[tool.devkit] api = [...]` in `pyproject.toml`, and a
    version whose major is above the last tag lets a breaking change through. It ships in v2.0.x, mostly in
    devkit-core, and later maps onto Q9's `package` interface.
24. **Q24 = a.** The GitHub milestones: v2.0.x maintenance, v3 design (land #96), v3.0 phases 1–7 (isolation
    first), v3 rollout, post-v3, v4, backlog (§10).

### 12.9 Late decisions, 2026-12-13

- **The `db` interface is `sql`.** Ids are unique in the whole model; the service layer, its `db-*` verbs and `db/`
  keep `db` (model-v3.md §7).
- **api-check and intended breaks** (#119, Q23). A breaking changelog fragment names the dotted paths whose
  breaking change `api-check` lets through (devkit-core v0.9.0).
- **#44 re-scoped.** web-next's stack-demo learnings move to the plans they now belong to: App Router scaffolds and
  the owned config to `web_serving: ssr` (#39), the Payload CMS option to several migration histories (#128), the
  Vercel deploy option to deploy and environments (#126). #44 stays in the backlog as the record.
- **The copier stale-choice rule** (spike #121). Copier drops a stored value that is no longer a choice, so a moved
  value reaches its new key through `_external_data.old`, and a retired choice gets an `_external_data` validator
  that stops the update and names the owned removal target (§6).

## 13. Open questions and follow-ups

No open owner questions: every agenda question is answered (§12.8), and revision 4 rewrote §1–§11 to the
reviewed model (Q13, Q18). New questions are added here, numbered from Q25.

Follow-ups for issues, not decisions:

1. **Generate the glossary and the type list** (§1, §2) from `types.json` into `docs/template/`, with the other Q4
   outputs, so they stop being hand-kept summaries.
2. **The model's known gaps** ([model-v3.md §9](model-v3.md#9-known-gaps-for-issues)): the `web-contract` /
   `python-clients` naming, the unchecked verb grammar, one table for `upgrade_v2` and `V3_DEFAULTS`, the
   declared-but-unchecked rules, generation readiness, `python.tool`'s release lifecycle (#68), and more
   negative tests.
3. **Q22 in the catalog.** Q22 says app-generic-mcp's v3 items are proved by the e2e profiles `mcp-app` and
   `crud-app` plus app-any-deck, and that the catalog shows app-generic-mcp as `mcp-app`'s real repo (adopting at
   stable). The model has neither yet: `mcp-app` has no `real_repo`, and neither profile is marked `e2e`.
4. **The SSR enhancement issue** (Q3) does not exist yet; #39 holds the plan.
