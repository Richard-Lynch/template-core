# The entity model (#95)

**Status:** v3.0.0 design, revision 3 (2026-12-13). The owner decisions in the decision log (§12) are binding,
and §1–§11 state the model they add up to, once, in the vocabulary of the owner's restructure (2026-12-09), which
is also the typed model in `tools/model/`. What is still undecided is in §13, numbered as the v3 decision agenda
(Q1–Q22). Nothing in §1–§11 pre-empts it: a passage that depends on an open question is marked **pending Qn**,
keeps the current terms, and gets a second pass once the owner answers.

## The goal (owner, 2026-12-04)

The model, its audit, and the generated outputs and checks have one purpose: **consistency across entities,
with a definition of done that a machine can check.**

- Every entity of a type meets the same expectations as its peers. A new stack, service, interface, binding,
  module kind, lifecycle or tool repo cannot quietly miss something its siblings have.
- Creating something new has two parts:
  - its **workflow skill**, the lifecycle that makes it (for example `make new-stack`);
  - its **scorecard**, a report checking it against every rule its type declares.

  It is **done** only when its scorecard is all green. A gap is either fixed or explicitly waived, with a
  reason and an issue.
- The scorecard is not a separate list of rules. It is the same set of base-class rules (§2) that the contract
  tests and `make conform` enforce, shown per entity (§9).

The owner has also asked for a **simpler, more integrated** model than the one below, reviewed by Codex and
Fable before it is built (§13, Q18).

## How to read this document

- **The model is code.** `tools/model/` (pydantic) holds every type, every entity and the resolver; `make model`
  exports it to [`model/`](model/): `model.json` (every entity), `model.schema.json`, `types.json` (every class
  with its fields and base-class rules) and `manifests/<setup>.json` (each example setup resolved into the repo it
  describes). `tests/test_model.py` keeps the model whole and the export current. This document explains the
  model; where the two disagree, the code is the record and the document is the bug.
- **The terms in §1 are used strictly.** If a word is not in §1, it is not part of the model.
- **v2** means what the template does today; **v3** marks a change. Every change to an adopted decision is in
  §11, and each becomes a new row in DECISIONS.md when its PR lands.
- **Rules are checked one of three ways:** **(D)** declarative, a test that compares declarations with the files;
  **(B)** behavioural, a rendered-project or e2e test that runs the thing; **(R)** reviewed, written down and
  reviewed because a machine cannot check it. Per AGENTS.md, the completion gate for every v3 PR is `make check`
  plus `make e2e`.

## 1. Glossary

**Repo and answers**

| Term           | Means                                                                                                     | Not to be confused with   |
| -------------- | --------------------------------------------------------------------------------------------------------- | ------------------------- |
| **template**   | template-core, the one copier template                                                                    | a module kind's scaffold  |
| **fleet repo** | a repo listed in `fleet.toml`, with the role `template`, `tool` or `generated`                            |                           |
| **tool repo**  | a fleet repo that other repos pin by exact tag: `devkit-core`, `workflows` (v3), `config-renovate`        |                           |
| **selection**  | a repo's answers as one structure: per stack, its package kind, capabilities and providers with their backends; plus unbound services (§6) | copier's flat answers file |
| **manifest**   | what a selection resolves to; rendered into a repo as the owned `.template/model.json` (§9)                | the answers file          |
| **profile**    | an example setup: a named selection with its purpose, labelled with a real repo where one exists (§8)     | a test-tier combination   |

**Layers**

| Term           | Means                                                                                                                         | Not to be confused with         |
| -------------- | ----------------------------------------------------------------------------------------------------------------------------- | ------------------------------- |
| **layer**      | a self-contained part of a repo: its own directory, declaration, make file and docs page; one of core, stack or service       | a module layer                  |
| **core**       | the layer every repo has: the root files, the config dirs and the areas                                                       |                                 |
| **stack**      | a layer with one language and toolchain: its own verbs, gate, lifecycles, package kinds and ports (`python`, `web`)           |                                 |
| **service**    | a layer that runs infrastructure in the checkout and has no toolchain and no gate (`db`)                                      | a compose service (a container) |
| **area**       | a top-level directory of the core with a `PURPOSE.md` and an owner (`make/`, `tools/`, `docs/`, `data/`, `logs/`)             |                                 |
| **config dir** | a top-level tool directory the core owns parts of (`.github/`, `.devcontainer/`, `.claude/`)                                  | an area                         |

**Contracts and how stacks meet them** (the names of the two port directions are pending Q5; whether a port
and its binding are one entity is pending Q6)

| Term                   | Means                                                                                                                                                        | Not to be confused with          |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------- |
| **interface**          | a contract between two parties, independent of how either side implements it: `rest`, `mcp`, `cli`, the client apps (`web-app`, `docs-site`, …), `db`, `storage`, `datasets`, `queue`, `schedule`, … | a workload                       |
| **port**               | a stack's declared use of one interface in one direction                                                                                                     |                                  |
| **capability**         | a port the stack **provides**: an inbound port its code implements (python's `rest`, web's `web-app`)                                                        | v2's "capability" (queue), retired |
| **provider**           | a port the stack **relies on**: an outbound port its code calls (python's `db`, web's `rest`)                                                                | a hosted backend                 |
| **binding**            | the adapter that implements one port: a **capability binding** offers the interface (FastAPI for rest), a **provider binding** relies on it (SQLAlchemy and Alembic for db) | the `integration` module kind    |
| **backend**            | what a provider binding talks to, of one kind: `service`, `hosted`, `stack` (another stack's capability), `external` or `local`                              | a service                        |
| **frontend**           | what talks to a capability binding: another stack's provider, an agent, a person, or external. Whether it stays an entity is pending Q7              |                                  |
| **migration runner** / **author** | the one tool that applies a database's migrations / a provider binding that contributes a migration history to it                                   |                                  |

**What a stack produces and runs**

| Term             | Means                                                                                                             | Not to be confused with |
| ---------------- | ----------------------------------------------------------------------------------------------------------------- | ----------------------- |
| **package kind** | what a stack's package is (python: `app`, `library`, `tool`); decides its artifacts and the ports it may use       | a module kind           |
| **artifact**     | what a build produces: an image, a wheel and sdist, a tool release, a static bundle                               |                         |
| **workload**     | a process that runs in production and hosts bindings (python: `api`, `worker`; web: `static`)                      | a dev service           |
| **dev service**  | a container in the checkout's compose project: a workload's or a backend's dev form (`dev`, `db`, `web`, `python-worker`, `minio`) | a workload              |

**Code inside a stack**

| Term             | Means                                                                                                    | Not to be confused with   |
| ---------------- | -------------------------------------------------------------------------------------------------------- | ------------------------- |
| **module**       | a named unit of app code; one `make module` call renders it, possibly as a **half** in more than one stack | a `.py` file              |
| **module kind**  | a module's shape (`feature`, `cli`, `integration`), declared per stack                                   | a package kind            |
| **module layer** | a layer inside a module: `domain`, `ports`, `application`, `adapters`, `ui`                              | a layer                   |
| **module flag**  | an option on `make module` that wires a module to one of the stack's providers (`DB=1`, `QUEUE=1`, `STORAGE=1`) | an answer                 |
| **example**      | a stack's removable example module (`hello`), generated from the module scaffold, removed by its off verb |                           |

**Operations and files**

| Term                    | Means                                                                                                                         | Not to be confused with    |
| ----------------------- | ----------------------------------------------------------------------------------------------------------------------------- | -------------------------- |
| **verb**                | a `make` target; every verb is a layer verb, a binding verb, a shared verb or a project target (§5.2)                         |                            |
| **gate**                | a layer's required CI: its caller, the workflow it calls, and the required checks in a ruleset                                |                            |
| **lifecycle**           | a critical action with exact steps (`lifecycles.toml`, `fleet.toml`): **scripted** (verbs, a skill, tests) or a **checklist** |                            |
| **lifecycle workflow**  | a CI workflow that belongs to a lifecycle and is not a gate (`drift.yml`, `docs.yml`, `release.yml`)                          |                            |
| **out-of-band step**    | a step outside the repo that a lifecycle needs (a GitHub App install, a PyPI trusted publisher); setup prints it with exact values | a project task             |
| **skill**               | a Claude Code skill that drives lifecycles through `make`                                                                     |                            |
| **scorecard**           | one row per base-class rule for an entity: pass, fail with a reason, or waived with a reason and an issue                     |                            |
| **part**                | a file or directory an entity brings into a repo, with its ownership                                                          |                            |
| **ownership**           | how the template treats a part over time: **owned** (rewritten on every update), **seeded** (written once; restored only by reseed; removal keeps an edited seed), **example** (removed by its off verb), **project** (never touched: anything no entity declares) | a layer's CODEOWNERS owner |

**Words with one meaning only.**

- **kind** is always qualified: _package kind_, _module kind_, _backend kind_, _interface kind_.
- **capability** is only the provide-side port (pending Q5). v2's queue "capability" is now the `queue` interface, which
  python relies on through a provider.
- **provider** is only the rely-on port. A third party's hosted service is a **hosted backend**.
- **feature** is only the module kind. **integration** is only the module kind.
- **stack** never means layer.
- Retired: **process** (split into dev service and workload), **option** (python's `docs` is the `docs-site`
  capability, `data` is the `datasets` provider), **client role** (a client is a stack that provides a
  client-app interface).

## 2. Entities

Every type has a **base class** that lists what every member must declare and have: fields, parts, verbs and
checks. A type's rules are its own plus its ancestors'. The scorecard checks one row per rule, the generators
produce what the rules require, and the docs render them. The rules below are summaries; `types.json` holds the
exact list.

The types follow one hierarchy:

1. repo and answers (selection, profile, manifest);
2. layers (core, stack, service; areas and config dirs);
3. contracts (interface);
4. ports and bindings (capability, provider; capability binding, provider binding; backend, frontend);
5. what a stack produces (package kind, artifact, workload, dev service);
6. code inside a stack (module kind, module layer, module flag, example);
7. operations (verb, gate, lifecycle, lifecycle workflow, out-of-band step, skill, scorecard);
8. fleet and files (tool repo, fleet repo, part and ownership).

Every entity has an id, a title, a one-line summary, a status and, when planned or deferred, an issue or a reason.

### 2.1 Layer

- **Declared in:** `template/<l>/layer.toml`; the core's is `template/layer.core.toml`. How the declarations and
  `tools/model/` stay one source is pending Q4.
- **Rules (every layer):**
  - (D) it has a declaration, one directory with a `PURPOSE.md` (core: the root and its areas), a make file
    `<l>/layer.mk` that appends its verbs to the `LAYER_*` lists, a docs page `docs/template/<l>.md` with a line
    in the generated index, and one CODEOWNERS line;
  - (D) it writes only its own paths and its declared `shared` paths
    (`test_a_layer_touches_only_its_directory_and_shared`);
  - (D) it has `copier.<l>.yml` only if it asks questions (`db` asks none, D106);
  - (D) every top-level path the template renders is an area, a config dir, a layer's directory or a declared
    root file. Project-created paths are allowed and ignored (`test_rendered_top_level_is_declared`).
- **Isolation** (owner, 2026-12-04; mechanism per briefs/08, decided 2026-12-08). Each layer, binding and module
  is as self-contained as possible:
  - **Leaf verbs are declared in isolation**, in their own layer's or binding's make file.
  - **Composite verbs are discovered, not templated.** `setup`, `check`, `lint`, `test`, `audit`, `upgrade` and
    the rest call every `<l>-<verb>` found through `$(wildcard */layer.mk)` and the bindings that are on, via
    per-verb `LAYER_*` lists (renamed from `STACK_*`). The composites read the same in every repo.
  - **Wiring is declared:** each layer declares what it `exports` (for example `DATABASE_URL`) and the core
    renders each stack's environment from those exports, so no layer's files name another layer.
  - **Docs are per layer:** README, AGENTS.md and REPO.md include a generated index of the present layers.
  - **Enforced** by contract tests (a ceiling on conditionals in shared files; no layer's name in another
    layer's files unless declared) and by lint where lint can.

**Core.** Defines the composite verbs, has the core gate, and declares its areas and config dirs; nothing
undeclared sits at the top level. Its config dirs' owned files are listed in its declaration, and project files
may sit beside them. Project targets live in `project.mk`, a seed.

**Stack.** Examples: `python`, `web`; planned: `ios`, `android`, `ansible` (#45); deferred: `web-next` (#39).

- **Rules:** it has the standard verbs `<s>-setup|check|lint|types|test|fix|audit|upgrade|add`; a gate; a skill
  `template-<s>`; a Renovate manager for its lockfile; at least one package kind and one module kind; an example
  module that exercises its capabilities (B); and it declares **every interface**: a capability, a provider, or
  n/a with a reason, per direction the interface allows. The model refuses to build otherwise, so the binding
  table is exhaustive and an undeclared stack × interface pair fails a test.
- **Conditional verbs.** A verb can have a `when`: `python-example-off` exists only when the package kind has
  modules. The name is derived; whether it exists is declared.

**Service.** Example: `db` (Postgres for the checkout).

- **Parts:** `<v>/services.yaml` (dev services, volumes, health checks), `<v>/layer.mk` with its service verbs
  (`db-shell`, `db-dump`, `db-restore`), its `exports`, and `docs/template/<v>.md`. It has **no toolchain and no
  gate**.
- **Volumes.** A **checkout volume** (`pgdata`) is removed by `make clean`. A **shared cache** (`uv-cache`,
  `pnpm-store`) belongs to the host and is kept. A layer declares which each of its volumes is.
- **Unbound use is first-class.** A service that no stack relies on still gets its verbs, `make urls`, docs that
  start with using it unbound, and its exports in every stack's containers; the project writes its own client.
  This keeps web + db and library + db valid (D102). A service selected with no stack relying on it is
  provisioning only (2.6).
- **Rules:** (D) dev services in `<v>/services.yaml`, each with a health check; (D) every volume declared as
  checkout or shared; (D) it exports its connection settings; (B) `make clean` removes checkout volumes only.
- **Why `service` stays a layer type** (the owner: **keep**, §12.7): a service is checkout infrastructure that can
  be selected unbound, so it needs its own directory, verbs and docs. A hosted backend's dev stand-in (MinIO) is
  not a service: its binding declares it.

### 2.2 Interface

- **What it is:** a contract, independent of either side. Each has an **interface kind** and the **directions**
  it allows (provide, consume):

  | Kind         | Interfaces                                          | Directions          |
  | ------------ | --------------------------------------------------- | ------------------- |
  | `api`        | `rest` (OpenAPI 3.1), `mcp` (tool schemas)          | provide and consume |
  | `command`    | `cli`                                               | provide             |
  | `client-app` | `web-app`, `docs-site`; planned `ios-app`, `android-app` | provide        |
  | `data`       | `db` (SQL, with migrations), `storage` (S3 API), `datasets` | consume      |
  | `messaging`  | `queue`, `schedule`; planned `email`                | consume             |
  | `commerce`   | planned `payments`                                  | consume             |

- **Rules:** it allows at least one direction; it names its contract format where it has one; at least one stack
  can bind it, or it is planned.
- **Contracts in v3 (topic 4):** a provided `rest` commits its contract (`python/contracts/openapi.json`); a
  consumer generates types, client and zod from the committed contract; staleness checks run in the gate.
  Breaking-change detection is not in v3.
- **Clients** (web now, iOS and Android planned, native iOS first, 3.2–3.3) are stacks that provide a
  client-app interface. There is no separate client role or `ui` interface.

### 2.3 Ports: capability and provider

_Pending Q5 (the names) and Q6 (merging each port with its binding)._

- **Declared in:** the stack, as `capabilities` and `providers`, plus `not_provided` / `not_consumed` with reasons.
- **Rules:** a port names one interface that allows its direction; it names its binding, or is planned; it may
  restrict the package kinds that can use it (`kinds`).
- **Capabilities today:** python `rest`, `mcp`, `cli`, `docs-site`; web `web-app`.
- **Providers today:** python `db`, `queue`, `schedule` (new), `storage` (new), `datasets`; web `rest` (new).
- A provider that modules opt into names its **module flag** (`db` → `DB=1`, `queue` → `QUEUE=1`,
  `storage` → `STORAGE=1`).

### 2.4 Bindings

A binding is the adapter that implements one port of its stack: its code paths, its make file `<s>/<i>.mk` when it
has verbs, its verbs, a skill section and docs. It is proved by at least one example setup that runs it (B).

**Capability binding.** Names the workload that hosts it, or is the image's entrypoint (a CLI); commits its
contract file when the interface has a contract format; has a smoke probe.

| Binding            | Adapter         | Hosted by   | Contract                      |
| ------------------ | --------------- | ----------- | ----------------------------- |
| `python.rest`      | FastAPI         | `python.api` | `python/contracts/openapi.json` |
| `python.mcp`       | FastMCP         | `python.api` | `python/contracts/mcp-tools.json` |
| `python.cli`       | Typer           | the image's entrypoint |                     |
| `python.docs-site` | Zensical + mike | none (published to GitHub Pages) |          |
| `web.web-app`      | React + Vite; nginx in prod | `web.static` |                     |

**Provider binding.** Lists the backends it can use (choosing one is an answer); has a fake for tests; declares
what it owns in its backend.

| Binding           | Adapter                                 | Backends                                   | Owns                                  |
| ----------------- | --------------------------------------- | ------------------------------------------ | ------------------------------------- |
| `python.db`       | SQLAlchemy + Alembic                    | `postgres-service`; planned `postgres-hosted` | the runner; the app's tables       |
| `python.queue`    | procrastinate                           | `queue-postgres`                           | `procrastinate_*`, a history in Alembic's format |
| `python.schedule` | procrastinate periodic tasks            | `schedule-queue`                           |                                       |
| `python.storage`  | S3 client                               | `s3-hosted` (MinIO stand-in)               |                                       |
| `python.datasets` | Polars + DuckDB                         | `data-dir`                                 |                                       |
| `web.rest`        | openapi-typescript + openapi-fetch + zod | `python-rest` (own), `vendor-rest` (external) |                                   |

**Backends.** Rules per kind: a `service` backend names the service layer it requires (selecting it implies the
service); a `hosted` backend declares a secret, a fake and a dev stand-in, which is a dev service declared by
its binding, not a service layer (MinIO for storage); a `stack` backend names the capability binding it uses
(web's rest backed by python's rest); `external` is another team's or vendor's interface through its committed
contract; `local` is files in the checkout.

**Migrations: the ownership rule, per database.**

- **Scope.** It covers databases whose migrations the template manages. An unbound database has no runner, and
  its schema is the project's (library + db stays like this).
- **The runner is `alembic` or `none`** (6.1). With `alembic`, python × db applies every history, and
  `db-migrate`, `db-revision`, `db-downgrade` and `db-reset` are its verbs (shared names that dispatch to the
  runner). `none` is for an app that brings its own migrations (#81).
- **Each table namespace has exactly one author,** keeping its own history in the runner's format: python × db
  authors the app's tables, python × queue authors `procrastinate_*`. Autogeneration covers only the runner's
  own namespace. A second stack binding the same database authors in the runner's format, or only reads.
- One history per author in v3; several histories are reserved for v4 (6.2).
- **Rules:** (D) one runner per database, one author per namespace (`test_one_runner_one_author_per_namespace`);
  (B) migrations apply from empty, reset and downgrade (L13's e2e).

**Rules for bindings:** (D) `test_a_binding_is_complete`: its parts exist and are declared.

### 2.5 Package kind, artifact, workload and dev service

These are separate things with declared links between them.

| Package kind     | Artifacts                                  | Workloads                               | Release           |
| ---------------- | ------------------------------------------ | --------------------------------------- | ----------------- |
| python `app`     | `python.image` (one image, one command per workload, 2.5) | `api` (derived), `worker` (chosen) | GHCR image (#17)  |
| python `library` | `python.wheel` (wheel + sdist)             | none                                    | PyPI              |
| python `tool`    | `python.tool-release` (#68)                | none                                    | `uv tool install` |
| web `app`        | `web.image` (nginx serving `web/dist`)     | `static` (derived)                      | GHCR image        |

- **Package kind.** Lists its artifacts and release path; decides which ports it may use. It is covered by at
  least one supported example setup. **An app with nothing selected is allowed** (2.3), with no special-case
  validator.
- **Artifact.** Has a build verb and, unless local-only, a publish verb; is smoked after it is built (B). v3
  builds and publishes the python and web images (F1).
- **Workload.** Has a command, a health check when it serves a network interface, a smoke verb, and a dev form (a
  dev service or a serve verb). It hosts at least one binding.
  - `api` is **derived** (2.1): it exists exactly when a binding it hosts (`rest`, `mcp`) is selected.
  - `worker` is chosen; it hosts `queue` and `schedule`. `schedule`'s only v3 backend is the queue
    (procrastinate periodic tasks), so a scheduled worker needs queue and db for now; a `standalone` backend
    comes later as a new value (F2).
  - A **CLI is the image's entrypoint, not a workload.** A CLI-only app and a worker-only app are supported; the
    v2 validator requiring rest or mcp goes.
  - web `static` is nginx with SPA fallback, proxying `/api` and `/mcp` to `api` only when web's rest backend is
    the repo's own; smoked by `web-smoke` plus a full-stack smoke (topic 10). SSR is pending Q3.
- **Dev service.** Defined only in its layer's `services.yaml`, named `<l>` or `<l>-<role>`, with a health check
  and declared volumes. v3 moves `worker` from the root `compose.yaml` to `python/services.yaml` as
  `python-worker`. The python `api` runs inside `dev` through `make python-serve`.
- **Rules:** (D) `test_dev_services_live_in_their_layer`; (B) each workload is smoked by its layer's smoke verb.

### 2.6 Code inside a stack: module kind, module layer, module flag, example

- **Module kinds are declared per stack**, each listing its module layers in order (optional ones marked), the
  capabilities its modules can serve, and the module flags they take:

  | Kind                 | Module layers                                                                                 | Serves                                      |
  | -------------------- | --------------------------------------------------------------------------------------------- | ------------------------------------------- |
  | python `feature`     | `domain < ports < application < adapters`; ports and adapters optional (**#86**)              | rest, mcp, cli, each when the app serves it |
  | python `cli`         | as declared                                                                                   | cli only (D131)                             |
  | python `integration` | as declared                                                                                   | none                                        |
  | web `feature`        | `domain < ports < adapters`, plus `ui` and test-only fakes; no application layer (D136)       | web-app                                     |
  | web `integration`    | as declared (v3, closing a peer gap)                                                          | none                                        |

- **Same name, same purpose.** A kind name means the same purpose on every stack (R).
- **A module has halves.** `make module NAME=x [KIND=k] [STACK=s]` renders a half in each stack that has kind
  `k`, or only in `s`. Module flags apply per half, map to providers, and are refused unless their provider is
  selected (D108).
- **Linter config.** import-linter's `layers` contract and the eslint-boundaries policy render from the declared
  module layers. `common` declares its own list, which fixes **#84**.
- **Example.** Generated from the module scaffold, never hand-edited; serves every capability the repo selects
  (B); has an off verb (`<s>-example-off`) that removes it and cleans up.
- **Rules:** (B) `test_adds_a_registered_module_that_passes_lint`; (D+B) `test_kind_layers_are_declared_and_rendered`,
  including a domain-only module; (B) `test_module_remove_removes_every_half`.

### 2.7 Operations: verb, gate, lifecycle, out-of-band step, skill

- **Verb.** Its name follows the grammar for its class (§5.2, derived by `dk names`); it has a `## ` description;
  it runs in the devcontainer unless declared host.
- **Gate** (its required-check shape is pending Q17). Belongs to each stack and to the core; services have none. Parts: the caller
  `.github/workflows/<l>.yml`, the workflow it calls `workflows/.github/workflows/<l>.yml@<exact tag>`, and the
  required checks in the layer's ruleset. **The required checks equal the caller's job checks**, in any job shape
  (python has one job, web one per target; D92, D137). The core's checks stay in `main.json` with its branch
  rules, so no live ruleset has to change.
  - (D) `test_a_gate_is_complete`; (D) every workflow file is a gate or belongs to a lifecycle; (B, fleet)
    `make fleet-pins` checks each called workflow's run steps are `make <declared target>` (a syntactic check).
  - Pending Q17: whether one stable required check per repo replaces the set equality.
- **Lifecycle.** A critical action with exact steps. **Scripted** lifecycles have verbs, a skill and tests;
  **checklist** lifecycles (L10) have steps and a verification. Every lifecycle declares its **out-of-band
  steps**, and its docs stay current with the model (R, on the scorecard). v3 adds every missing lifecycle and
  merges L9c+L9e ("Turn a layer's example off") and L2+L2b ("Add a module", every half).
- **Lifecycle workflow.** `drift.yml`, `docs.yml`, `release.yml`: each belongs to a lifecycle and has no required
  checks.
- **Out-of-band step.** Where it happens, the exact values, and a check verb where one can exist (the Renovate
  App, PyPI trusted publishers, the Pages source, the settings credential). **Setup is guided:** setup verbs print
  exactly what is left to do and point to the right doc (9.2).
- **Self-completing updates** (topic 9.6). Each update step is declared as derived or live state;
  `make update-check` runs in the update PR's gate; runtime state is rebuilt by the devcontainer's start. For
  live state (repo settings), the PR fails until `make repo-apply` is run; CI applying it needs the credential in
  §13, Q16.
- **Skill.** Its name matches its directory and its description says when to use it; it names its lifecycles and
  they name it; every target it mentions exists; it follows the shared section order (R). Skills are on the
  scorecard; evals wait for v4.

### 2.8 Tool repo and fleet

Every tool repo has exact `vX.Y.Z` tags, a Renovate manager wherever it is pinned, exemption from the cooldown
(config-renovate#13), and a fleet row with releases through F1. **v3:** one `workflows` repo replaces
workflows-python and workflows-web (§7). (D) the fleet and pin tests, plus `test_every_tool_repo_is_pinned_and_managed`.

### 2.9 Parts and ownership

- Every entity lists its **parts** with their ownership; the resolver collects the parts of everything a
  selection brings into the manifest's path list. A path no entity declares is the project's.
- A seed is listed in `copier.yml` twice (`_skip_if_exists` and a reseed `_exclude`); owned config carries
  `managed by template-core`. `remove-stack` deletes a stack's unedited seeds outside its directory and keeps
  edited ones (D113). Pins, DECISIONS rows and friction (L14, L15) are unchanged.

### 2.10 Selection and profile

- **Selection** is the one input: per stack, its package kind, the capabilities it provides, the providers it
  relies on with the backend chosen for each, and its chosen workloads; plus services selected unbound.
  Everything else is resolved from it: layers (a service backend implies its service), workloads, artifacts, dev
  services, gates, lifecycles, skills, verbs and paths.
- **Profile** is an example setup (§8): a selection with its purpose, how it differs from its neighbours, and a
  real repo where one exists.

## 3. Relationships

| Relation          | From → to                                                | Cardinality                          | Declared in                   | Enforced                |
| ----------------- | -------------------------------------------------------- | ------------------------------------ | ----------------------------- | ----------------------- |
| `provides`        | stack → interface, through a capability                  | 0..many; exhaustive with n/a         | the stack                     | model build + (D)       |
| `relies_on`       | stack → interface, through a provider                    | 0..many; exhaustive with n/a         | the stack                     | model build + (D)       |
| `implemented_by`  | port → binding                                           | 1, or none while planned             | the port                      | model build             |
| `backed_by`       | provider binding → backend                               | ≥ 1; one chosen per repo             | the binding                   | (D)                     |
| `requires`        | service backend → service; stack backend → capability binding | 1                               | the backend                   | resolver + (D)          |
| `stands_in`       | hosted backend → dev service                             | 1                                    | the backend                   | (D)                     |
| `runs_migrations` | provider binding → database                              | 0..1 per database (1 when managed)   | the binding's `owns`          | (D)                     |
| `authors`         | provider binding → table namespace                       | exactly 1 per namespace              | the binding's `owns`          | (D) + (B) L13           |
| `hosts`           | workload → binding                                       | ≥ 1                                  | the workload                  | (D) + (B) smoke         |
| `produces`        | package kind → artifact                                  | ≥ 1                                  | the package kind              | (D)                     |
| `runs`            | artifact → workload                                      | many (one command each)              | the artifact                  | (B) smoke               |
| `has_dev_service` | layer or binding → dev service                           | many                                 | `services.yaml`               | (D)                     |
| `exports`         | layer → environment variables                            | many                                 | the layer                     | (D)                     |
| `has_kind`        | stack → module kind                                      | ≥ 1                                  | the stack                     | (D)                     |
| `has_layer`       | module kind → module layer                               | ordered; optional marks              | the module kind               | (D+B)                   |
| `flags`           | module flag → provider                                   | 1                                    | the module flag               | validator + (D)         |
| `gated_by`        | stack and core → caller → workflow → required checks     | 1:1:1, set-equal checks              | the gate                      | (D) + fleet (B)         |
| `driven_by`       | scripted lifecycle → skill → verbs                       | 1 skill; ≥ 1 verb                    | `lifecycles.toml`             | `test_lifecycles.py`    |
| `needs`           | lifecycle → out-of-band step                             | many                                 | the lifecycle                 | (D)                     |
| `uses_workflow`   | lifecycle → lifecycle workflow                           | many                                 | the lifecycle                 | (D)                     |
| `has_part`        | entity → part                                            | many                                 | the entity                    | (D) + `conform`         |
| `pins`            | repo → tool repo                                         | exact tag                            | Renovate managers             | (D) + `fleet-pins`      |
| `labelled_by`     | profile → selection (+ real repo)                        | 1                                    | the catalog                   | (D)                     |

## 4. Where things live (v3)

```
tools/model/                                              the model (template-core only; not rendered)
template/
  layer.core.toml copier.core.yml lifecycles.toml         core: declaration, questions, lifecycles
  Makefile project.mk compose.yaml renovate.json5 …       core root files (project.mk is a seed)
  make/ tools/ docs/ data/ logs/                          areas
  .github/ .devcontainer/ .claude/                        config dirs
  .template/model.json.jinja                              the manifest (§9), owned, written by make dogfood
  python/  layer.toml copier.python.yml layer.mk services.yaml lifecycles.toml
           db.mk queue.mk storage.mk                      provider bindings with verbs
           contracts/                                     committed contracts (openapi.json, mcp-tools.json)
           scaffold/{feature,cli,integration}/            module kinds
  web/     layer.toml copier.web.yml layer.mk services.yaml lifecycles.toml contracts/ scaffold/{feature,integration}/
  db/      layer.toml layer.mk services.yaml lifecycles.toml   a service: no questions, no gate
```

Interfaces have no directory. `queue`'s backend lives in db's Postgres as the procrastinate tables, and its
python binding is `python/queue.mk`. The MinIO stand-in for storage is declared by `python.storage`.

## 5. Naming

Paths and identifiers derive from names; semantics come from declarations (where the deriving lives is pending
Q4). One function, `dk names` (v3), does
all the deriving, and everything else uses it: the generators, the contract tests, `make conform` and the fleet
check. Users reach all of these through `make` (D63).

### 5.1 Paths and identifiers

| Thing           | Name                                                                                                                                                   |
| --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| layer           | `<l>/`, `<l>/layer.toml`, `<l>/layer.mk`, `copier.<l>.yml` (when it asks questions), `docs/template/<l>.md`, skill `template-<l>`, `dk <l> <verb>`      |
| binding         | id `<s>.<i>`; make file `<s>/<i>.mk`; skill `template-<s>-<i>` (v3: `template-db-migrations` → `template-python-db`)                                    |
| dev services    | in `<l>/services.yaml`, named `<l>` (a stack's own dev server) or `<l>-<role>`, e.g. `python-worker` (v3 renames `worker`)                             |
| volumes         | checkout `<l>-<purpose>` (compose prefixes the checkout); shared caches `<tool>-cache` / `<tool>-store` (external)                                     |
| gate            | `.github/workflows/<l>.yml` → `workflows/.github/workflows/<l>.yml`; ruleset `ci-<l>.json` (core: `main.json`); check names declared per gate          |
| answers         | the selection's copier keys are open (§13, Q8); fleet constants: `workflows_ref` (one)                                                             |
| module kinds    | `<s>/scaffold/<kind>/`; rendered at the stack's modules root                                                                                           |

### 5.2 Targets

There are four classes of verb:

1. **Layer verbs: `<l>-<verb>`.**
   - **Standard verbs**, required of every stack: `setup`, `check`, `lint`, `types`, `test`, `fix`, `audit`,
     `upgrade`, `add`.
   - **Declared verbs**, each with a `when`: `example-off`, `serve`, `smoke`, `build`, `build-image`, `publish`,
     `docs`, `docs-build`, `docs-deploy`, `api-check`, `contract`, `test-on`, `test-live`, `worker-ping`, and a
     service's own (`db-shell`, `db-dump`, `db-restore`).
   - **v3 renames:** python's unprefixed `serve`, `smoke`, `build`, `example-off`, `test-on`, `test-live`,
     `api-check`, `docs-deploy` and `worker-ping` gain the `python-` prefix; `deps` and `deps-sync` become
     `module-deps` and `module-deps-sync` (9.4).
2. **Binding verbs: `<s>-<i>-<verb>`,** unambiguous even when two stacks bind one interface.
3. **Shared verbs.** Core verbs that dispatch to every layer that has the verb: `setup`, `check`, `lint`, `fix`,
   `test`, `audit`, `upgrade`, `module`, `module-remove`, `urls`, `clean`, `update`, `scorecard`, `conform`,
   `update-check` and the rest of the core's. The runner's `db-migrate`, `db-revision`, `db-downgrade` and
   `db-reset` are shared too: they dispatch to the database's runner binding, so the everyday names stay and
   always reach the one binding that may write. The allowlist lives in the core's declaration.
4. **Project targets.** Anything in `project.mk`. Not checked.

**Renames are breaking.** Every v3 rename changes docs, skills, lifecycles and CI at once, inside one major
release, with no aliases. The CHANGELOG lists each rename.

## 6. Answers in v3, and how a v2 repo upgrades

A repo's answers are one **selection**. The jobs-service-plus-web setup, for example:

```yaml
stacks:
  python:
    kind: app
    capabilities: [rest, mcp, cli]          # api is derived from rest and mcp
    providers: { db: postgres-service, queue: queue-postgres, datasets: data-dir }
    workloads: [worker]
  web:
    kind: app
    capabilities: [web-app]                 # the static workload is derived
    providers: { rest: python-rest }        # web_api: own; vendor-rest is external, none omits it
services: []                                # unbound services only; db is implied by postgres-service
```

- **Pending Q8 and Q5:** how this maps onto copier questions (§13, Q8): the owner asked for a proposal. The decided
  answer semantics it must keep are: `api` derived (2.1); `queue_backend` an answer (2.2); an app with nothing
  allowed (2.3); one image, one command per workload (2.5); a service with no stack relying on it is
  provisioning only (2.6); `web_api: none|own|external` (4.1, here web's rest provider and its backend);
  `web_serving` an answer (10).
- **Single source of truth.** No two answers or files are kept in sync by hand; one is derived from the other.
- **Renovate skips majors of template-core.** The fleet's copier manager disables major updates, because a
  Renovate copier PR would re-ask the new questions with their defaults and silently drop answers. Renovate still
  opens v3.x minors and patches.
- **One upgrade command for every version,** with no version-specific targets (12.4). Its exact form is pending
  (§13, Q14). It calls `dk answers upgrade`, which rewrites `.copier-answers.yml` from v2 keys to v3 keys
  preserving every value, removes the v2 keys, and runs copier with the rewritten answers. The rewrite is a pure
  function with a table test over every v2 key and value. How a v2 repo, whose `make update` is the v2 one,
  reaches it is decided by the bootstrap spike (§13, Q15).
- **Tested.** For every profile that existed in v2, a rendered-update test renders v2.x, upgrades it, and compares
  the result with a fresh v3 render. The tests also cover edited seeds, examples turned off, and a failed render
  rolled back with `git restore`. Nothing may be lost.
- **Fleet.** F2 runs the upgrade repo by repo (`make fleet-propagate` opens the PRs); the pilot goes first.

## 7. Recategorisations (v2 → v3)

1. **Workflows.**
   - **v2:** workflows-python runs the core's gate, drift, docs, build and the image cache; workflows-web runs
     web's gate; the devcontainer runner action exists twice.
   - **v3:** one `Richard-Lynch/workflows` repo, seeded from workflows-python's history and tags, with
     workflows-web folded in: one runner action and `core.yml`, `python.yml`, `web.yml`, `drift.yml`, `docs.yml`,
     `build.yml`; first tag v4.0.0. Not a rename, because Actions does not follow redirects for `uses:`. The old
     repos are archived once `make fleet-pins` shows nothing calls them; the owner deletes them.
2. **Queue and worker.** v2: `worker` is an interface, requires db, and its dev service sits in the root compose.
   v3: `queue` is an interface python relies on, with backend `queue-postgres`; python × queue authors
   procrastinate's namespace; `worker` is a workload with its dev service in `python/services.yaml`.
3. **db.** v2: called a stack (D106), its python binding spread across `{% if %}` blocks, `db-*` in python's
   `stack.mk`. v3: db is a service with its own `layer.mk` and verbs; python × db is a provider binding with
   `python/db.mk`, is the runner, and the shared `db-*` verbs dispatch to it.
4. **Options and roles.** v2's `features`/`has_docs` options and the proposed client role are folded into ports:
   `docs` is the `docs-site` capability, `data` the `datasets` provider, a client a stack providing a client-app
   interface.
5. **Core.** v2: implicit. v3: `layer.core.toml`, areas and config dirs declared, `main.json` kept.
6. **Modules.** Kinds declared per stack; module layers and served interfaces declared; halves and flags
   explicit; one L2.
7. **Gates and lifecycle workflows.** §2.7.
8. **Names and words.** §1 and §5: generated and enforced.

## 8. The catalog of profiles

### 8.1 Shape

A profile is a selection with `purpose`, `differs` (how it differs from its neighbours), `real_repo` (a fleet repo
that has this shape) or `target_repo` (one it is the intended shape for), `status`, `issue` and `e2e`. The data is
`tools/model/data/catalog.py`; `make model` writes each profile's resolved manifest to
[`model/manifests/`](model/manifests/).

### 8.2 Maintenance

- **Statuses** (12.2): `supported | planned | deferred | refused`; `planned` needs an issue and `deferred` a
  reason. The e2e and coverage requirements apply only to `supported` profiles. (The model also marks v3
  additions `new`; see §13, Q12.)
- **Valid:** every `supported` profile resolves with no problems and passes the validators (D).
- **Rendered:** every `supported` profile renders with the full fast lint; `e2e` profiles run the gate in
  `make e2e` (B). This is separate from the pairwise tier, which skips the project lint.
- **Covered:** every implemented interface, backend, binding, workload and module kind appears in at least one
  supported profile (D).
- **Honest:** every `refused` profile is refused by a validator with its reason; every `planned` profile names an
  open issue (D). The principle is the owner's: **support any combination that is physically possible and
  reasonable**; a validator refuses only what cannot work.
- **Matching** (12.1): a profile's own answers, with no defaults expanded, must hold in the repo (scalars equal,
  lists a subset). Specificity is the number of values the profile lists; ties are a catalog error (D). A repo
  that matches nothing is `custom`. The manifest records the match and REPO.md shows it.
- **Docs:** `make dogfood` writes `docs/template/catalog.md`: per profile, its answers, what it is for, and what
  you get, all derived. Every generated repo links prominently to it.

### 8.3 The profiles

| Group     | Profiles (real or target repo)                                                                                                     |
| --------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| bare      | `bare` (config-renovate)                                                                                                           |
| libraries | `library` (devkit-core until #68), `library-docs` (agent-sessions), `library-db`                                                   |
| tools     | `cli-tool` (target: devkit-core; #68)                                                                                              |
| apps      | `empty-app`, `cli-app`, `rest-service`, `mcp-service`, `app-default`, `data-service`, `crud-service`, `storage-app`                 |
| jobs      | `jobs-service`, `enqueue-only`, `worker-app`, `scheduled-worker`                                                                   |
| services  | `db-only`                                                                                                                          |
| web       | `spa` (vendor API), `static-site` (no API), `web-db`, `full-stack`, `full-stack-db` (app-any-deck), `ui-on-vendor-plus-mcp`        |
| planned   | `ios-app`, `android-app`, `next-app` (#39, deferred), `ansible-role` (#45; target: ansible-mac)                                    |

`library-db` and `web-db` keep an unbound db with no runner; in `web-db` the browser never connects to it.

## 9. Enforcement

- **In template-core:** `tests/test_model.py` keeps the model whole and its export current; the base-class rules
  become (D) contract tests; the rendered and e2e tests hold the (B) checks. The gate is `make check` plus
  `make e2e`.
- **The manifest** (12.3a; what generates it is pending Q4). Generated repos don't get the declarations (`layer.toml` and `lifecycles.toml` are
  excluded from renders), so `make dogfood` writes `template/.template/model.json.jinja`, each layer's fragment
  wrapped in its condition, and copier renders the repo's scoped, owned `.template/model.json`: the selection, the
  resolved entities, their derived names, their verbs with `when` resolved, gates, bindings, parts with ownership,
  the matched profile and the template version. A contract test keeps it identical to a fresh dogfood; a
  generated repo never regenerates it, and `make update` brings a new one.
- **`make conform`** (`dk conform`, in the core gate) checks a generated repo against its manifest: each owned
  part present, verbs match the grammar, each gate complete, rulesets equal callers, each binding present.
  Project files and targets are ignored. This absorbs **#26**. Hand edits to owned files stay `make drift`'s job.
- **Across the fleet.** `make fleet-pins` adds the workflow run-line check (§2.7).
- **Scorecards.** `make scorecard [TYPE=<type>] [NAME=<name>]` (`dk scorecard`) prints one row per rule:
  **pass**, **fail** with the reason, or **waived** with its reason and issue, read from the declaration's
  `waivers`. The contract tests fail on any unwaived failure. Every `new-*` lifecycle ends with the scorecard, and
  its skill does not call the work done until it is green. `make dogfood` writes `docs/template/scorecards.md`, so
  gaps between peers can be seen at a glance; generated repos get the same report through `make conform`.
- **Generators.** `make new-stack NAME=`, `make new-service NAME=`, `make new-binding STACK= INTERFACE=` and
  `make new-kind STACK= KIND=` write a declaration with every derived part as a stub, so `make check` passes
  before any real code exists. L6 is driven by them.
- **CI/CD enforces everything mechanical:** drift, staleness, bad config and Renovate update completeness; lint
  enforces structural rules where it can, alongside the contract tests (8.4).

## 10. Order of work

v3 is the model and correctness, plus building and publishing the python and web images (F1). Environments,
secrets and running deploys are v4, with slots reserved in v3 for deploy targets, hosted backends and several
migration histories (1.2). Anything that renames or re-keys goes in v3; only additive things wait for v4.
Isolation comes first because every later PR builds on it (briefs/08). The issue decomposition is drafted
separately; this section stays at phase level.

| Phase | What                                    | Covers                                                                                                                                                                                                                                                                                                                       |
| ----- | --------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 0     | Settle the design                       | The open questions (§13) with the owner; the simpler, integrated model, reviewed by Codex and Fable; the Selection → copier proposal; the bootstrap spike; the F5 credential check; the issue decomposition.                                                                                                                  |
| 1     | Isolation (briefs/08)                   | `layer.mk` for every layer including services, `<s>/<i>.mk` per binding; `STACK_*` → `LAYER_*`; `exports`-driven wiring (no layer names another); per-layer docs and the generated index; the conditional ceilings and cross-layer name checks, in tests and lint.                                                        |
| 2     | The model in the template               | Declarations and `tools/model/` as one source; `dk names`; the manifest by dogfood; the glossary in `docs/template/`; the §5 renames; contract tests from the base-class rules with their fixes (#84, #86, dev-service locations, lifecycle merges, gates as set equality); scorecards and waivers.                         |
| 3     | Answers and upgrade                     | The selection as copier questions; derived `api`; workloads; CLI-only, worker-only and empty apps; `dk answers upgrade` and the upgrade command; the Renovate major rule; per-profile upgrade tests.                                                                                                                          |
| 4     | Ports, bindings and contracts           | `queue` with `queue_backend`; `schedule` with `schedule_backend: queue` (F2); `web_api: none|own|external` with the committed contract, generated types, client and zod, and staleness checks (topic 4); the migrations runner `alembic|none` (#81); service verbs, wiring and docs including `db-dump`/`db-restore` (topic 5); hosted storage: the S3 API, MinIO stand-in, adapter, fake and declared secret (F4); the `tool` package kind (#68). |
| 5     | Build, ship and CI                      | The `workflows` repo and the caller move; python and web images built and published to GHCR (#17); static serving: nginx, `web_serving`, `web-smoke` and a full-stack smoke (#85).                                                                                                                                         |
| 6     | Operations (topic 9)                    | Skill criteria on the scorecard; `out_of_band` steps with guided setup; every missing lifecycle; `module-deps`; the peer gaps (web `integration`, `web-test-live`, the `template-python` skill); self-completing updates and `make update-check`; live state failing the PR until applied, and CI applying it once the F5 credential exists; generators; `make conform` (#26); the fleet run-line check; SECURITY.md and the licence question (#20). |
| 7     | Friction (11.1 = b)                     | All of it: #84 and #86 (phase 2), #81 (phase 4), #77 (phase 6), #80 (a devkit-core release the v3 smoke needs), #82 (`startup()` and `instructions` on the owned `Module`), #83 (the web module contract for an app shell; see §13, Q1), #99 (PyPI pending publishers, an out-of-band step) and #104 (`devcontainer-lock.json` left uncommitted).                                                                         |
| 8     | Catalog, release and fleet              | The catalog docs and coverage checks; e2e profiles; v3.0.0; the pilot (app-any-deck), then the fleet by `make fleet-propagate`. app-generic-mcp (#37) adopts only once the template is stable (v3 or v4).                                                                                                                   |

## 11. Decisions this supersedes or extends

Each becomes a new DECISIONS.md row when its PR lands.

| Adopted                                       | Change                                                                                                        |
| --------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| D106 (db is a stack)                          | db is a **service** with `layer.mk` and verbs; python × db is a provider binding and the runner               |
| D92 (one caller and ruleset per stack)        | one **gate** per layer with set-equal required checks; lifecycle workflows separate; core keeps `main.json`  |
| D137 (workflows-web)                          | one `workflows` repo                                                                                          |
| D63 (make is the entrypoint)                  | unchanged; generators and `dk names` / `conform` / `answers upgrade` / `scorecard` are behind `make`          |
| D120 (module kinds)                           | kinds declare module layers, served interfaces and flags per stack; halves and `STACK=` explicit             |
| D110, D111 (worker is an interface; needs db) | `queue` is an interface python relies on, with a backend; `worker` is a workload; module jobs take `QUEUE=1` |
| D134 (web proxies to `dev:8000`)              | the proxy exists only when web's rest backend is the repo's own API                                          |
| D86 (four module layers)                      | the layers stay; `ports` and `adapters` are optional per kind (#86)                                           |
| D131 (the `cli` module kind)                  | kept; what each kind serves is declared (§2.6)                                                                |
| D108 (per-module db option)                   | kept; module flags map to providers (`DB=1`, `QUEUE=1`, `STORAGE=1`)                                          |
| D102 (web + db, library + db)                 | kept: unbound services are first-class                                                                        |
| D23 (no `_migrations`)                        | kept; the v3 upgrade is the upgrade command + `dk answers upgrade`, and Renovate skips template-core majors    |
| D20 (the `data` option), `has_docs`           | the `datasets` provider and the `docs-site` capability                                                         |
| (the proposed client role, 3.1)               | a client is a stack that provides a client-app interface                                                       |
| (no scheduling)                               | `schedule` is an interface with backend `queue` (F2)                                                           |
| (migrations always Alembic)                   | the runner is `alembic` or `none` (6.1, #81)                                                                   |
| (images built, not published)                 | v3 publishes the python and web images to GHCR (#17)                                                           |
| (target names, `stack.mk`, answer keys)       | renamed per §5 and §6, breaking, in v3.0.0                                                                    |

## 12. Decision log

The decisions behind §1–§11, by date. Brief numbers (2.1, 8.5) refer to [briefs/](briefs/); F-numbers are the
follow-ups on the decision board. Where a later entry changed an earlier one, the later entry is the one in force,
and §1–§11 state it.

### 12.1 Codex review, 2026-12-04

| #   | Finding                                                                                    | Resolution                                                                                    |
| --- | ------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------- |
| 1   | One owner per store contradicts procrastinate sharing db's Postgres                        | one runner per database, one author per table namespace (§2.4)                                |
| 2   | `conform` has no source of truth in rendered repos                                         | the owned `.template/model.json` manifest (§9)                                                |
| 3   | v2→v3 answer changes would be silently lost by Renovate copier PRs                         | Renovate skips majors; the upgrade command runs `dk answers upgrade`; upgrade tests (§6)       |
| 4   | web + db and library + db are valid today (D102)                                           | unbound services are supported (§2.1)                                                         |
| 5   | "Process" conflates dev containers, prod workloads and artifacts                           | separate entities with declared links (§2.5)                                                  |
| 6   | Binding verbs collide when two stacks bind one service; `example-off` missing for libraries | `<s>-<i>-<verb>`; shared runner verbs; verbs carry a `when` (§5.2)                           |
| 7   | Modules aren't uniform across stacks                                                       | kinds declared per stack; "same name, same purpose" is (R) (§2.6)                             |
| 8   | Not every top-level dir is an area or layer; some invariants aren't machine-checkable      | config dirs and project paths; rules marked D/B/R (§2.1)                                      |
| 9   | Gate shapes differ; the core uses `main.json`; L10 has no skill                            | set equality, `main.json` kept; checklist lifecycles (§2.7)                                   |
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
  deploy targets, hosted backends and several migration histories (1.2); #68 and #20 in v3 (1.3).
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
- **External backends (7):** v3 builds one hosted backend to prove the shape (7.1 = b); storage first (7.2).
- **Isolation (8):** all four a (8.1–8.4), plus lint enforcement, and services get `layer.mk` (8.5 = yes).
- **Skills and lifecycles (9):** the skill criteria, evals in v4; `out_of_band` steps with guided setup; all
  missing lifecycles; `module-deps`; peer gaps closed in v3; self-completing updates; live state fails the PR
  until applied (9.6 = a).
- **Static serving (10):** nginx, `web-smoke` plus a full-stack smoke, `web_serving` an answer.
- **Friction (11):** all of it in v3, including #83 (11.1 = b), which overtakes 11.2 (a design note for #83);
  what is left of it is §13, Q1.
- **Mechanics (12):** matching and statuses accepted (12.1, 12.2); the manifest by dogfood (12.3a); the bootstrap
  decided by a spike, under the one-command rule (12.4).

### 12.4 Follow-ups, 2026-12-09

- **F1:** the line holds: v3 = model and correctness plus building and publishing the python and web images.
- **F2 = c:** `schedule` is its own interface; in v3 its only backend is the queue; `standalone` later.
- **F3, F7, F8:** the explanations were clear; the decisions stand.
- **F4 = storage:** v3 builds hosted storage (S3 API, MinIO stand-in, adapter, fake, declared secret).
- **F5 = a:** CI converges repo settings with a dedicated credential. Which credential is §13, Q16.
- **F6:** the owner asked for a plainer explanation; it is §13, Q1.

### 12.5 Bindings both ways, base classes, type hierarchy, 2026-12-09

From the owner's review of the v3 matrix page (artifact QWM4FNFwo5czDCNSEGcxu5), reviewed by Fable.

- A binding is a stack's implementation of a contract in one of two directions; interfaces get bindings too.
- Bindings are exhaustive: every stack × interface pair is declared (bound, planned, or n/a with a reason).
- Every type has a base class whose rules the scorecard enforces, the generators produce and the docs render.
- The type hierarchy in §2.
- Corrections: library + db stays unbound with no runner; `web-db` stays supported; a CLI is the image's
  entrypoint, not a workload; a hosted backend's dev stand-in is a dev service declared by its binding.
- Its three open questions are §13, Q2, Q3 and Q17.

### 12.6 The model as code, 2026-12-09

The owner restructured the types, and the model became `tools/model/`. This is the vocabulary of §1–§11:
interfaces for every contract including client apps and data and messaging; ports (capabilities and providers)
with exhaustive n/a; capability and provider bindings; backends and frontends; the docs option as the
`docs-site` capability, the data option as the `datasets` provider, the client role as "provides a client-app
interface", module flags mapped to providers, workloads hosting bindings with `api` derived; and the selection as
the one input. Browse it in the model explorer (artifact YPXEUMLRQc4yraCBGf4erg); publishing the explorer with the
template's docs is #114.

### 12.7 Owner, 2026-12-09 to 2026-12-13

- **`service` stays a layer type** ("keep"; §12.6's first question).
- **`frontend`:** "explore both" (§13, Q7).
- **Selection → copier questions:** "you tell me": a proposal is needed (§13, Q8).
- **A simpler, more integrated model,** reviewed by Codex and Fable; the explorer's library setup looked thin
  (§13, Q18).
- **The upgrade command:** the owner wrote it as `make update v3`, passing the version as an argument so a repo
  can move to any version (§13, Q14).
- **F5:** reuse an existing admin token if one fits (§13, Q16).
- **app-generic-mcp** adopts only once the template is stable, v3 or v4 (2026-12-13).
- **web-next is deferred**; its learnings are on #39 (2026-12-13).

## 13. Open questions

Numbered as the v3 decision agenda, so the owner deals with one list. None is decided here. Each names its
source; "Fable n" is Fable's model review of 2026-12-09.

**A. Scope and behaviour**

1. **Q1. How does #83 get done inside v3?** 11.1 = b put all friction in v3, including #83 (the web module
   contract for an app shell); the owner asked for a plainer explanation (F6), and 11.2 (a design note first) is
   what is left. _Source: board F6, briefs/11._
2. **Q2. Should python get a `rest` provider for other teams' APIs,** a client generated from their committed
   OpenAPI as web does? Today python uses `integration` modules; the model lists it as planned. _Source: §12.5._
3. **Q3. Is SSR a `web_serving: ssr` value of web, or the web-next stack (#39, deferred)?** _Source: §12.5._

**B. Model shape**

4. **Q4. One source, everything else generated.** `layer.toml`/`lifecycles.toml` with `dk names` (§2.1, §5, §9)
   and `tools/model/` (§12.6) cannot both be the source. Which is, and what does it generate? _Source: §12.3's
   single-source principle; §12.6; Fable 10._
5. **Q5. The names of the two port directions:** capability/provider, or provides/uses? "Provider" also meant a
   hosted vendor in briefs/07 and F4. _Source: §12.6; Fable 3._
6. **Q6. Merge each port with its binding?** Fable proposes one entity per port with the adapter fields on it,
   nullable while planned, removing two collections and the validator that keeps the halves agreeing.
   _Source: Fable 1._
7. **Q7. `frontend`: declared or derived?** The owner said "explore both". Fable proposes deriving it from other
   stacks' providers that point at a capability, plus an audience from the interface kind. _Source: §12.6's
   second question; Fable 2._
8. **Q8. How the selection maps onto copier questions.** The owner asked for a proposal. Fable proposes questions
   generated from the model: name; stacks; per stack its kind (only when there is a choice), capabilities and
   providers; a backend only when there is a real choice; switchable workloads; the example toggle; unbound
   services last. The selection also lacks the example toggle and the parameters. _Source: §12.6's third
   question; Fable 9._
9. **Q9. Should a library provide something?** The owner found the library setup thin: it resolves to no ports and
   no workloads, though its point is a public API, a release and optionally docs. _Source: owner, 2026-12-09._
10. **Q10. Generate the consume-side adapters from a structured contract?** Fable proposes a structured
    `Contract` per interface (format, a generator per language, fake, stand-in, env vars) for interfaces with a
    wire contract (rest, storage, db's connection half); capabilities, queue and schedule stay declared.
    _Source: Fable 8._
11. **Q11. Must planned stacks declare every interface?** Fable proposes exhaustiveness for supported stacks only,
    and dropping `consume` from `mcp`, which every stack refuses. _Source: Fable 5._
12. **Q12. Fable's cleanup batch:** keep child-to-parent references only, stop reading meaning out of ids, drop
    `VerbClass.BINDING`, `Workload.derived` and `Status.NEW`, the "what am I building" module order, every path a
    `Part` with `Part.when` and an overlap check, globally unique ids, and the missing parts. _Source: Fable 4, 6
    and 7._
13. **Q13. Rewrite §1–§11 or mark them superseded?** Revision 3 rewrites them in the current terms with
    **pending** markers; the second pass follows Q4–Q8. _Source: Fable 3._

**C. Mechanics**

14. **Q14. The upgrade command:** `make update VERSION=<v>` (§12.3) or `make update v3` (the owner, 2026-12-09:
    no dash, the version passed as an argument)? _Source: briefs/12 (12.4); the board._
15. **Q15. The v2 → v3 bootstrap:** run the spike now, and what is the fallback if copier cannot see the old
    answers? _Source: briefs/12 (12.4)._
16. **Q16. Which credential lets CI converge repo settings (F5)?** The owner wants an existing admin token reused
    if one fits. "No suitable token exists" was checked only against the fleet repos' secrets and the host's
    `gh` token, so it is unverified. _Source: board F5; owner, 2026-12-09._
17. **Q17. One stable required check per repo,** so renaming a job never blocks a PR? _Source: §12.5._

**D. Sequencing and roadmap**

18. **Q18. Review the simplified model before decomposing?** The owner asked for a simpler, more integrated
    model reviewed by Codex and Fable; only Fable has reviewed it so far. _Source: owner, 2026-12-09._
19. **Q19. Does #117 (changelog fragments, one release PR) move ahead of v3?** _Source: the roadmap._
20. **Q20. Do #111, #115 and #116 stay after v3?** _Source: the roadmap._
21. **Q21. `Richard-Lynch/workflows`: confirm the name, and when to create it.** _Source: §7._
22. **Q22. With app-generic-mcp adopting only at "stable", how are its v3 items (#80, #81, #82) proved?**
    _Source: §12.7; briefs/11._
