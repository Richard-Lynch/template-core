# The entity model (#95)

**Status:** proposal for v3.0.0, revision 2 (2026-12-04). This revision follows Codex's review; §12 lists every finding and how it was resolved. The owner will review it next.

## The goal (owner, 2026-12-04)

The model, its audit, and the generated outputs and checks have one purpose: **consistency across entities, with a definition of done that a machine can check.**

- Every entity of a type meets the same expectations as its peers. A new stack, service, capability, binding, module kind, lifecycle or tool repo cannot quietly miss something its siblings have.
- Creating something new has two parts:
  - its **workflow skill**, the lifecycle that makes it (for example `make new-stack`);
  - its **scorecard**, a report checking it against every expectation its type declares.

  It is **done** only when its scorecard is all green. A gap is either fixed or explicitly waived, with a reason and an issue.
- The scorecard is not a separate list of rules. It is the same set of invariants (§2, §3) that the contract tests and `make conform` enforce, shown per entity (§9).


template-core already keeps many of its rules as data and tests: `layer.toml`, `lifecycles.toml`, `fleet.toml` and `test_contracts.py`. The connections between those pieces, however, are conventions that people carry in their heads. This document defines every entity, how entities relate, how each is named, and what enforces each rule. The terms in §1 are used strictly throughout: if a word is not in §1, it is not part of the model.

**v2** means what the template does today; **v3** marks a change. Every change to an adopted decision is listed in §11, and each will become a new row in DECISIONS.md.

**What can be enforced.** Each invariant is enforced in one of two ways:

- **(D) declarative:** a test that compares declarations with the files;
- **(B) behavioural:** a rendered-project or e2e test that runs the thing.

Where a rule cannot be machine-checked, it is written down and reviewed instead of tested, and is marked **(R)**. Per AGENTS.md, the completion gate for every v3 PR is `make check` plus `make e2e`.

## 1. Glossary

| Term                                     | Means                                                                                                                                                                                                                                 | Not to be confused with         |
| ---------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------- |
| **template**                             | template-core, the one copier template                                                                                                                                                                                                | a module kind's scaffold        |
| **fleet repo**                           | a repo listed in `fleet.toml`, with the role `template`, `tool` or `generated`                                                                                                                                                        |                                 |
| **tool repo**                            | a fleet repo that other repos pin by exact tag: `devkit-core`, `workflows` (v3), `config-renovate`                                                                                                                                    |                                 |
| **layer**                                | a directory of the template that has an owner and a declaration; it has one **layer type**                                                                                                                                            | a module layer                  |
| **core**                                 | the layer every repo has: the root files, the config dirs and the areas                                                                                                                                                               |                                 |
| **stack**                                | a layer that brings a toolchain: a language, a lockfile and a gate (`python`, `web`)                                                                                                                                                  |                                 |
| **service**                              | a layer that brings infrastructure to the checkout and has no toolchain (`db`); see also **capability**                                                                                                                               | a compose service (a container) |
| **capability**                           | something an app uses that a service provides, selected on its own, with a **backend** (v3: `queue`, backend `postgres` on `db`)                                                                                                      | a service                       |
| **binding**                              | a stack's code, targets and skill for using one service or capability                                                                                                                                                                 | the `integration` module kind   |
| **migration runner** / **schema author** | the one tool that applies a database's migrations / anything that contributes a migration history to it                                                                                                                               |                                 |
| **area**                                 | a top-level directory of the core with a `PURPOSE.md` and an owner (`make/`, `tools/`, `docs/`, `data/`, `logs/`)                                                                                                                     |                                 |
| **config dir**                           | a top-level tool directory the core owns parts of (`.github/`, `.devcontainer/`, `.claude/`)                                                                                                                                          | an area                         |
| **dev service**                          | a container that runs only in the checkout's compose project (`dev`, `db`, `web`, `worker`)                                                                                                                                           | a workload                      |
| **workload**                             | something that runs in production: an entrypoint, a health check and a smoke probe (python: `api`, `worker`)                                                                                                                          | a dev service                   |
| **artifact**                             | what a stack builds to ship: an image, a wheel or sdist, a static bundle                                                                                                                                                              |                                 |
| **interface**                            | how a caller reaches a stack's code: `rest` and `mcp` are served by the `api` workload, and `cli` is a command                                                                                                                        | a workload                      |
| **package kind**                         | what a stack's package is (python: `app`, `library`; `tool` is planned, #68)                                                                                                                                                          | a module kind                   |
| **option**                               | an optional piece of a stack: dependencies, seed code and tests (python: `data`, `docs`)                                                                                                                                              | the `feature` module kind       |
| **example**                              | a layer's removable example code, the `hello` module, toggled by `<layer>_example`                                                                                                                                                    |                                 |
| **module**                               | a named unit of app code; one `make module` call renders it, possibly as a **half** in more than one stack                                                                                                                            | a `.py` file                    |
| **module kind**                          | a module's shape (`feature`, `cli`, `integration`), declared per stack                                                                                                                                                                | a package kind                  |
| **module flag**                          | a choice made per module (`DB=1`, `WORKER=1`, `STACK=`)                                                                                                                                                                               | an answer                       |
| **module layer**                         | a layer inside a module: `domain`, `ports`, `application`, `adapters`, `ui`                                                                                                                                                           | a layer                         |
| **target**                               | a `make` target; every target is a layer target, a binding target, a shared verb or a project target (§5.2)                                                                                                                           |                                 |
| **gate**                                 | a layer's required CI: its caller, the workflow it calls, and the required checks in a ruleset                                                                                                                                        |                                 |
| **lifecycle workflow**                   | a CI workflow that belongs to a lifecycle and is not a gate (`drift.yml`, `docs.yml`, `release.yml`)                                                                                                                                  |                                 |
| **lifecycle**                            | a defined operation (`lifecycles.toml`, `fleet.toml`): either **scripted** (targets, a skill, tests) or a **checklist** (a one-off such as L10)                                                                                       |                                 |
| **skill**                                | a Claude Code skill that drives a scripted lifecycle's targets through `make`                                                                                                                                                         |                                 |
| **ownership**                            | how the template treats a file over time: **owned** (rewritten on every update), **seeded** (written once; restored only by reseed; removal keeps an edited seed), **example** (removable by its target), **project** (never touched) | a layer's CODEOWNERS owner      |
| **manifest**                             | v3: the rendered, owned `.template/model.json`, which holds the declarations and names for this repo's layers (§9)                                                                                                                    | the answers file                |
| **profile**                              | a named combination of answers in the catalog (§8), labelled with a real example                                                                                                                                                      | a test-tier combination         |

**Words with one meaning only.**

- **kind** is always qualified: _package kind_ or _module kind_.
- **feature** is only the module kind; the python question `features` becomes `python_options`.
- **integration** is only the module kind.
- **stack** never means layer.
- **process** is retired; it is split into dev service and workload.

## 2. Entities

Each entity is defined by four things:

- **Declared in:** the one place its source lives.
- **Parts:** paths derive from its name (§5). Its semantics (owner, requirements, axes, capabilities) come from its declaration.
- **Invariants:** each is marked D, B or R and names its test.
- **v3:** marks a change from v2.

### 2.1 Layer (all types)

- **Declared in:** `template/<l>/layer.toml`. In v3 the core also gets one, `template/layer.core.toml`.
- **Fields:** `name`, `type`, `owner`, `requires`, `shared`, `root_owned`, `axes`, and in v3 `verbs`, `bindings`, `workloads`, `artifacts`.
- **Parts:**
  - `<l>/`
  - `<l>/PURPOSE.md`
  - `docs/template/<l>.md`
  - a CODEOWNERS line
  - `copier.<l>.yml`, but only if the layer asks questions. `db` asks none (D106), and that stays.
- **Invariants:**
  - (D) A layer writes only `<l>/` and its `shared` paths (`test_a_layer_touches_only_its_directory_and_shared`).
  - (D) It has one CODEOWNERS line.
  - (D, v3) It has the parts its type requires (`test_a_layer_has_its_types_parts`).
  - (D, v3) Every top-level path the template renders is an area, a config dir, a layer's directory or a declared root file. Project-created directories are allowed and are ignored (`test_rendered_top_level_is_declared`).

### 2.2 Stack

- **Examples:** `python`, `web`. Planned: `ansible` (#45), `web-next` (#39).
- **Parts:**
  - `<s>/layer.mk` (v3; it was `stack.mk`), holding the stack's verbs (§5.2);
  - a gate (§2.11);
  - `.claude/skills/template-<s>/`;
  - a Renovate manager for its lockfile;
  - an example, if the stack declares one.
- **Conditional verbs.** A verb can have a `when`. For example, `python-example-off` exists only when `python_kind == 'app'`, because a library has no example. The verb's name is derived; whether it exists is declared.
- **Invariants:**
  - (D, v3) The stack has its standard verbs, each under its `when` (`test_a_stack_has_its_verbs`).
  - (B) The verbs run: the e2e drives each stack's gate.

### 2.3 Service

- **Examples:** `db` (Postgres for the checkout).
- **Parts:**
  - `<v>/services.yaml`, with its dev services, checkout volumes and health checks;
  - the wiring into `dev`: `depends_on` and the `.env.example` keys, such as `DATABASE_URL`;
  - `docs/template/<v>.md`.
- **No toolchain.** A service has no `layer.mk` and no gate (D106 called db a stack; §11 replaces that).
- **Volumes.** A **checkout volume** (`pgdata`) is removed by `make clean`. A **shared cache** (`uv-cache`, `pnpm-store`) belongs to the host and is kept. A layer declares which kind each of its volumes is.
- **Unbound use is supported.** A service with no binding still gives the checkout its infrastructure, and the project writes its own client. This is how v2 supports web + db and library + db (D102), and v3 keeps it.
- **Invariants:**
  - (D, v3) The service has no toolchain parts.
  - (D, v3) Every volume is declared as checkout or shared.
  - (B) `make clean` removes the checkout volumes only (existing e2e).

### 2.4 Capability (v3: queue)

- **What it is.** A capability is selected on its own, but its storage lives in a service. `queue` with `queue_backend: postgres` requires `db`, and lives in db's Postgres as the procrastinate tables. A later `redis` backend would bring a service of its own.
- **What it adds.** Selecting the capability adds bindings (python × queue) and no directory, so it is declared in the core's declaration rather than as a layer.
- **Independence:**
  - An app can enqueue jobs with no worker (the jobs are for another repo's worker).
  - A worker can run on schedules with no queue (§2.6).
- **Invariants:**
  - (D, v3) Each backend's `requires` holds, through a copier validator and a test.
  - (B) The `jobs-service` profile runs in e2e, and `enqueue-only` once it is supported.

### 2.5 Binding

- **Declared in:** the stack's `layer.toml`, as `[bindings.<v>]` (v3). Fields:
  - `paths`: code inside `<s>/`;
  - `targets`;
  - `skill`;
  - `lifecycle`;
  - `runner`: is this binding its database's migration runner;
  - `authors`: the migration histories it contributes.
- **Parts:**
  - `<s>/<v>.mk`, included when `<v>` is on;
  - the skill `template-<s>-<v>`.
- **The ownership rule, per database (v3, replacing "one owner per store"):**
  - **Scope.** The rule covers databases whose migrations the template manages. An unbound database (§2.3) has no runner, and its schema is the project's.
  - **Exactly one runner.** Python × db's Alembic is the runner: it applies every history, and `db-reset` and `db-downgrade` are its targets.
  - **Each table namespace has exactly one author.** Each author keeps its own history in the runner's format:
    - python × db: the app's branch, all tables except `procrastinate_*`;
    - python × queue: procrastinate's branch, `procrastinate_*` (as `migrations/env.py` and D113 do today).
  - **Autogeneration covers only the runner's own namespace.** This is the exclusion `env.py` already makes.
  - **A second stack binding the same database** authors its history in the runner's format, or it only reads.
- **Invariants:**
  - (D, v3) The binding's parts exist and are declared (`test_a_binding_is_complete`).
  - (D, v3) One runner per database, one author per namespace (`test_one_runner_one_author_per_namespace`).
  - (B) Migrations apply from empty, reset, and downgrade (L13's e2e).

### 2.6 Dev service, workload and artifact (v3; they replace "process")

These are three separate things with optional links between them.

| Stack          | Dev form                                                                                           | Workload (prod)                       | Artifact                             |
| -------------- | -------------------------------------------------------------------------------------------------- | ------------------------------------- | ------------------------------------ |
| python app     | `api`: `make python-serve` inside `dev`, not its own container; `worker`: the `python-worker` dev service | `api` (uvicorn, `/healthz`), `worker` | the prod image (`python/Dockerfile`) |
| python library | none                                                                                               | none                                  | wheel + sdist (`python-build`)       |
| web            | `web` dev service (Vite)                                                                           | v3: `web_serving: static` (an nginx image serving `web/dist`, SPA fallback, and `/api` and `/mcp` proxied to `api` only when web uses the repo's own API; see §13 and briefs/04) or, deferred, `ssr` (a Node server); **#85** builds `static` | the static bundle (`web/dist`) or the SSR server image |

- **Declared in:** `[workloads.<w>]` (`serves`, `consumes`, `smoke`, `health`) and `[artifacts.<a>]` in the stack's `layer.toml`. Dev services stay in `<l>/services.yaml`.
- **Worker:** a workload that consumes the queue when the queue capability is on, and runs schedules otherwise (procrastinate periodic tasks need its queue, so a schedules-only worker needs a scheduler choice; see §8, profile `scheduled-worker`).
- **v3 changes:**
  - The `worker` dev service moves from the root `compose.yaml` to `python/services.yaml` and is renamed `python-worker` (§5.1), with its compose references.
  - The answer moves from `interfaces` to `python_workloads`.
- **Invariants:**
  - (D, v3) Dev services are defined only in their layer's `services.yaml` (`test_dev_services_live_in_their_layer`).
  - (B) Each workload is smoked by its layer's `<l>-smoke` (`python-smoke`, `web-smoke` with #85). A CLI-only app's smoke runs the CLI; a worker-only app's pings the worker.

### 2.7 Interface

- **Rule:** an interface is how a caller reaches the code. `rest` and `mcp` are served by `api`; `cli` is the app's own command.
- **Rule (owner, 2026-12-04):** an app may serve any non-empty mix of interfaces and workloads. A CLI-only app and a worker-only app are supported in v3; the v2 validator (`copier.python.yml:47`, rest or mcp required) is wrong and goes. Without `rest` or `mcp` there is no `api` workload, and the image's entrypoint is the CLI or the worker.
- **Incomplete:** `ui` and clients (web, later iOS and Android) are not modelled yet; see §13 and briefs/03.
- **Invariant:** (B) `test_a_module_serves_the_apps_interfaces`, per kind (below).

### 2.8 Package kind, option and example

- **Package kinds (python):**
  - `app`: one pinned Python, an image, workloads;
  - `library`: the SPEC 0 window, a PyPI release, `api-check`, no workloads, no example;
  - `tool`: planned (#68).
  - Web has no package kind yet; it is always an app.
- **Declared in:** `layer.toml [package_kinds.<k>]`, which lists the interfaces, workloads, options, verbs and lifecycle workflows each kind allows.
- **Options:** `python_options`, a multiselect: `data` (D20) and `docs` (`has_docs` folds into it).
- **Example:** declared per layer as `example = { question, target, module }` with a `when`, all three names derived.
- **Invariants:**
  - (D, v3) Answers outside a package kind's allowances are refused by a validator (`test_package_kind_allows`).
  - (D, v3) Examples use the derived names.

### 2.9 Module, module kind, module layer

- **A kind is declared per stack.** `<s>/scaffold/<kind>/copier.yml` gains a v3 block with:
  - `layers`: in order, with the optional ones marked;
  - `interfaces`: those it can serve;
  - `flags`: which module flags it takes.
- **Examples:**

  | Kind                 | Layers                                                                                      | Interfaces                                  |
  | -------------------- | ------------------------------------------------------------------------------------------- | ------------------------------------------- |
  | python `feature`     | `domain < ports < application < adapters` (ports and adapters optional; this fixes **#86**) | rest, mcp, cli, each when the app serves it |
  | python `cli`         | (as declared)                                                                               | cli only (D131)                             |
  | python `integration` | (as declared)                                                                               | none                                        |
  | web `feature`        | `domain < ports < adapters`, plus `ui` and test-only fakes                                  |                                             |

  Web has no application layer (D136).

- **Same name, same purpose.** A kind name means the same purpose on every stack, so `feature` is "a vertical slice of the domain". The shape and interfaces can differ per stack, and each stack declares its own. This is reviewed (R), not tested.
- **A module has halves.** `make module NAME=x [KIND=k] [STACK=s]` renders a half in each stack that has kind `k`, or only in `s` when `STACK=` is given. Module flags such as `DB=1` and `WORKER=1` (v3: `QUEUE=1`) apply per half and keep their validators (D108).
- **Linter config.** import-linter's `layers` contract and the eslint-boundaries policy render from the declared layers. The `common` package declares its own layer list, which fixes **#84**.
- **Invariants:**
  - (B) `test_adds_a_registered_module_that_passes_lint`.
  - (D+B, v3) `test_kind_layers_are_declared_and_rendered`, including a domain-only module.
  - (B, v3) `test_module_remove_removes_every_half`.

### 2.10 Areas, config dirs and project files

- **Areas:** each area has a `PURPOSE.md` with `name`, `purpose` and `owner` (template or project).
- **Config dirs:** `.github/`, `.devcontainer/` and `.claude/`. Their owned files are listed in the core's declaration, and project files may sit beside them.
- **Project targets** live in `project.mk`, a seed. They are part of the grammar's fourth class, project targets, and are never checked against the grammar.

### 2.11 Gate and lifecycle workflow

- **A gate** belongs to each stack and to the core; services have none (§2.3). It has three parts:
  - the caller `.github/workflows/<l>.yml`;
  - the workflow it calls, `workflows/.github/workflows/<l>.yml@<exact tag>`;
  - the required checks, in the layer's ruleset.
- **The rule is a set equality:** the ruleset's required checks equal the caller's job checks, in any job shape. Python has one job; web has one job per target (D92, D137).
- **The core's ruleset.** The core's checks live in `main.json` (D92), alongside its branch rules. That stays: v3 does not split it, so no live ruleset has to change. The declaration names each layer's ruleset file.
- **Lifecycle workflows** (`drift.yml`, `docs.yml`, `release.yml`) each belong to a lifecycle row (v3: a `workflows = [...]` field) and have no required checks.
- **Invariants:**
  - (D, v3) `test_a_gate_is_complete`: the caller exists and pins `workflows` by exact tag; the required checks equal the job checks.
  - (D, v3) Every workflow file is either a gate or belongs to a lifecycle.
  - (B, fleet) `make fleet-pins` reads each called workflow at its pinned tag and checks that each job's run step is `make <target>` with a declared target. This is a syntactic check of the run line, not proof of what the job means.

### 2.12 Lifecycle and skill

- **Scripted lifecycles** need targets, a skill and tests. **Checklist lifecycles** (`type = "checklist"`, for example L10) need only `how` and `verifies` (v3 makes the distinction explicit; the existing tests already let L10 through).
- **v3 merges:**
  - L9c and L9e become **L9c "Turn a layer's example off"**.
  - L2 and L2b become **L2 "Add a module"**, covering every half. Today L2b names `web-test` as its target, which is wrong.

### 2.13 Tool repo

Every tool repo has these properties:

- exact `vX.Y.Z` tags;
- a Renovate manager wherever it is pinned;
- exemption from the cooldown (config-renovate#13);
- a fleet row, with releases through F1.

**v3 change:** `workflows` replaces workflows-python and workflows-web (§7.1).

**Invariant:** (D) the existing fleet and pin tests, plus (D, v3) `test_every_tool_repo_is_pinned_and_managed`.

### 2.14 Ownership, seeds, pins, decisions, friction

Ownership as defined in §1 already has tests: seeds are written once, patterns are anchored, and reseeding happens on `add-stack`. `remove-stack` deletes a stack's unedited seeds outside its directory and keeps edited ones (D113). Pins, DECISIONS rows and friction (L14, L15) are unchanged. They are listed here so the model is complete.

## 3. Relationships

| Relation          | From → to                                                       | Cardinality                       | Declared in                  | Enforced                |
| ----------------- | --------------------------------------------------------------- | --------------------------------- | ---------------------------- | ----------------------- |
| `requires`        | layer/capability/backend → layer                                | many                              | declarations                 | copier validators + (D) |
| `binds`           | stack → service/capability                                      | 0..many; a service may be unbound | `[bindings]`                 | (D)                     |
| `runs_migrations` | binding → database                                              | 0..1 per database (1 when managed) | `[bindings] runner`          | (D)                     |
| `authors`         | binding → table namespace                                       | exactly 1 per namespace           | `[bindings] authors`         | (D) + (B) L13           |
| `has_dev_service` | layer → dev service                                             | many                              | `services.yaml`              | (D)                     |
| `ships`           | stack/package kind → workload, artifact                         | many                              | `[workloads]`, `[artifacts]` | (B) smoke               |
| `serves`          | workload → interface                                            | many                              | `[workloads] serves`         | (B)                     |
| `consumes`        | workload → capability                                           | optional                          | `[workloads] consumes`       | (D)                     |
| `allows`          | package kind → interfaces, workloads, options, verbs, workflows |                                   | `[package_kinds]`            | validator + (D)         |
| `has_kind`        | stack → module kind                                             | many                              | `<s>/scaffold/<k>/`          | (D)                     |
| `has_layer`       | module kind → module layer                                      | ordered; optional marks           | the kind's `copier.yml`      | (D+B)                   |
| `gated_by`        | stack (and core) → caller → workflow → required checks          | 1:1:1, set-equal checks           | declaration + derived names  | (D) + fleet (B)         |
| `driven_by`       | scripted lifecycle → skill → targets                            | 1 skill; ≥ 1 target               | `lifecycles.toml`            | `test_lifecycles.py`    |
| `uses_workflow`   | lifecycle → lifecycle workflow                                  | many                              | `lifecycles.toml`            | (D)                     |
| `pins`            | repo → tool repo                                                | exact tag                         | Renovate managers            | (D) + `fleet-pins`      |
| `labelled_by`     | profile → example (+ real repo)                                 | 1                                 | `catalog.toml`               | (D)                     |

## 4. Where things live (v3)

```
template/
  layer.core.toml copier.core.yml lifecycles.toml       core: declaration, questions, lifecycles
  Makefile project.mk compose.yaml renovate.json5 …      core root files (project.mk is a seed)
  make/ tools/ docs/ data/ logs/                         areas
  .github/ .devcontainer/ .claude/                       config dirs
  .template/model.json.jinja                             the manifest (§9), owned
  python/  layer.toml copier.python.yml layer.mk services.yaml lifecycles.toml
           db.mk queue.mk                                bindings
           scaffold/{feature,cli,integration}/           module kinds
  web/     layer.toml copier.web.yml layer.mk services.yaml lifecycles.toml scaffold/feature/
  db/      layer.toml services.yaml                      a service: no questions, no layer.mk, no gate
```

The `queue` capability has no directory. Its `postgres` backend lives in db, and its python binding is `python/queue.mk`.

## 5. Naming

Paths and identifiers derive from names. Semantics come from declarations. One function, `dk names` (v3), does all the deriving, and everything else uses it: the generators, the contract tests, `make conform` and the fleet check. Users reach all of these through `make` (D63).

### 5.1 Paths and identifiers

| Thing           | Name                                                                                                                                                                                                                                       |
| --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| layer           | `<l>/`, `<l>/layer.toml`, `copier.<l>.yml` (when the layer asks questions), `docs/template/<l>.md`, skill `template-<l>`, dk `dk <l> <verb>`                                                                                               |
| stack make file | `<s>/layer.mk`; binding `<s>/<v>.mk`                                                                                                                                                                                                       |
| dev services    | in `<l>/services.yaml`, named `<l>` (a stack's own dev server) or `<l>-<role>`, e.g. `python-worker` (v3 renames `worker`)                                                                                                                 |
| volumes         | checkout `<l>-<purpose>` (compose prefixes the checkout); shared caches `<tool>-cache` / `<tool>-store` (external)                                                                                                                         |
| gate            | `.github/workflows/<l>.yml` → `workflows/.github/workflows/<l>.yml`; ruleset `ci-<l>.json` (core: `main.json`); check names declared per gate (python has one job, web one per target; §2.11)                                                                               |
| answers         | shared: `stacks`, `services`, `capabilities`; per layer: `<l>_<name>` (`python_kind`, `python_interfaces`, `python_workloads`, `python_options`, `python_example`, `web_example`, `queue_backend`); fleet constants: `workflows_ref` (one) |
| binding skill   | `template-<s>-<v>` (v3: `template-db-migrations` → `template-python-db`)                                                                                                                                                                   |
| module kinds    | `<s>/scaffold/<kind>/`; rendered at the stack's modules root                                                                                                                                                                               |

### 5.2 Targets

There are four classes of target:

1. **Layer verbs: `<s>-<verb>`.**
   - **Standard verbs**, required of every stack: `setup`, `check`, `lint`, `types`, `test`, `fix`, `audit`, `upgrade`, `add`.
   - **Declared verbs**, each with a `when`: `example-off`, `serve`, `smoke`, `build`, `docs`, `docs-build`, `docs-deploy`, `api-check`, `test-on`, `test-live`, `deps`, `deps-sync`, `worker-ping`.
   - **v3 renames:** python's unprefixed `serve`, `smoke`, `build`, `example-off`, `test-on`, `test-live`, `deps`, `deps-sync`, `api-check`, `docs-deploy` and `worker-ping` all gain the `python-` prefix.
2. **Binding verbs: `<s>-<v>-<verb>`.** Example: `python-db-revision`. This is unambiguous even when two stacks bind one service.
3. **Shared verbs.** Core targets that dispatch to every layer that has the verb: `setup`, `check`, `lint`, `fix`, `test`, `audit`, `upgrade`, `module`, `module-remove`, `urls`, `clean`, and the rest of the core's targets.
   - **Service verbs** are shared too: `db-migrate`, `db-revision`, `db-downgrade` and `db-reset` dispatch to the database's runner binding. The everyday names therefore stay, and they always reach the one binding that may write.
   - The allowlist lives in the core's declaration.
4. **Project targets.** Anything in `project.mk`. Not checked.

**Renames are breaking.** Every v3 rename changes docs, skills, lifecycles and CI at the same time, inside one major release, with no aliases. This follows the owner's standing rule: make a breaking change rather than leave stale names. The CHANGELOG lists each rename.

## 6. Answers in v3, and how a v2 repo upgrades

```yaml
stacks: [python, web]
services: [db]
capabilities: [queue]
queue_backend: postgres
python_kind: app
python_interfaces: [rest, mcp, cli]
python_workloads: [api, worker] # api exactly when rest or mcp is on (validator); a cli-only app has none
python_options: [data, docs]
python_example: true
web_example: true
```

Copier `_migrations` stay forbidden (D23), so the upgrade path is the following.

- **Renovate skips majors of template-core.** The fleet's copier manager uses `matchUpdateTypes: ["major"]` → `enabled: false`. A Renovate copier PR would re-ask the new questions with their defaults and silently drop answers. Renovate still opens v3.x minors and patches.
- **`make update VERSION=v3.0.0` does the upgrade.** It is a make target, so this is our own code, not a copier task. It calls `dk answers upgrade`, which:
  1. rewrites `.copier-answers.yml` from v2 keys to v3 keys, preserving every value: `stacks: [python, db, web]` and `interfaces: [rest, mcp, worker]` become `stacks: [python, web]`, `services: [db]`, `capabilities: [queue]`, `python_interfaces: [rest, mcp]` and `python_workloads: [api, worker]`; `has_docs: false` becomes `python_options` without `docs`;
  2. removes the v2 keys;
  3. runs copier with the rewritten answers.

  The rewrite is a pure function with a table test that covers every v2 key and value.

- **Tested.** For every catalog profile that existed in v2, a rendered-update test renders v2.x, upgrades it, and compares the result with a fresh v3 render of the same profile. Nothing may be lost.
- **Fleet.** F2 runs the upgrade repo by repo (`make fleet-propagate` opens the PRs). The pilot goes first.

## 7. Recategorisations (v2 → v3)

1. **Workflows.**
   - **v2:** workflows-python runs the core's gate, drift, docs, build and the image cache; workflows-web runs web's gate; the devcontainer runner action exists twice.
   - **v3:** one `Richard-Lynch/workflows` repo, seeded from workflows-python's history and tags, with workflows-web folded in. It has one runner action and `core.yml`, `python.yml`, `web.yml`, `drift.yml`, `docs.yml` and `build.yml`, and its first tag is v4.0.0.
   - **No rename:** GitHub Actions does not follow redirects for `uses:`.
   - **Archive** the old repos once `make fleet-pins` shows nothing calls them. The owner deletes them.
2. **Queue and worker.**
   - **v2:** `worker` is an interface, requires db, and its dev service sits in the root compose.
   - **v3:** `queue` is a capability with a backend; python × queue is a binding that authors procrastinate's namespace; `worker` is a workload, with its dev service in `python/services.yaml`.
3. **db.**
   - **v2:** called a stack (D106). Its python binding is spread across `{% if %}` blocks, and `db-*` lives in python's stack.mk.
   - **v3:** db is a service; python × db has `[bindings.db]` and `python/db.mk`, is the runner, and the shared `db-*` verbs dispatch to it.
4. **Core.**
   - **v2:** implicit.
   - **v3:** `layer.core.toml`, areas and config dirs declared, `main.json` kept.
5. **Words.** The glossary (§1) and the answer prefixes (§6).
6. **Modules.** Kinds declared per stack, layers and interfaces declared, halves and flags explicit, one L2.
7. **Gates and lifecycle workflows.** §2.11.
8. **Names.** §5: generated and enforced.

## 8. The catalog of profiles

### 8.1 Shape

`catalog.toml` (v3) lists named profiles:

```toml
[[profile]]
id = "mcp-service"
extends = "defaults"                     # every unlisted answer takes the template default
answers = { stacks = ["python"], python_kind = "app", python_interfaces = ["mcp"] }
for = "An MCP server that gives agents tools over a personal API"
real = "app-generic-mcp"                 # a fleet repo, when one exists
status = "supported"                     # supported | planned | deferred | refused
issue = 37                               # required for planned
reason = ""                              # required for refused (the validator's message) and deferred
e2e = false
```

### 8.2 Maintenance

- **Valid:** every `supported` profile passes the validators (D).
- **Rendered:** every `supported` profile renders with the full fast lint. `e2e = true` profiles run the gate in `make e2e` (B). This is a separate check from the pairwise tier, which proves less: pairwise rows skip the project lint.
- **Covered:** every **implemented** axis value appears in at least one supported profile, as does every service, capability, binding, workload and module kind. `planned` values are excluded until they ship (D).
- **Honest:**
  - every `refused` profile is refused by a validator, with its `reason`;
  - every `planned` profile names an open issue (D);
  - every currently valid combination the catalog calls unwanted is either refused (a breaking change, recorded in §11) or kept as supported.
- **Matching:** a repo's profile is the most specific supported profile whose answers are a subset of the repo's answers. Ties are a catalog error (D). The manifest records the match, and REPO.md shows it.
- **Docs:** `make dogfood` writes `docs/template/catalog.md`. For each profile it lists the answers, what the profile is for, and what you get: layers, bindings, workloads, interfaces, artifacts, gates and lifecycles, all derived.

### 8.3 First profiles (the matrix review, step 2, completes this list)

| Profile            | Answers (beyond defaults)             | For                                                       | Real repo                  | Status                                                             |
| ------------------ | ------------------------------------- | --------------------------------------------------------- | -------------------------- | ------------------------------------------------------------------ |
| `bare`             | no stacks                             | a config or docs repo (a Renovate preset)                 | config-renovate, workflows | supported (`test_update.py:137`)                                   |
| `library`          | python library                        | a published client library                                |                            | supported                                                          |
| `library-docs`     | + `docs`                              | a library with versioned docs                             |                            | supported                                                          |
| `library-db`       | python library + db (unbound)         | a library whose tests run against Postgres                |                            | supported (infrastructure only)                                    |
| `cli-tool`         | python tool                           | a CLI installed with `uv tool install`                    | devkit-core                | planned (#68)                                                      |
| `rest-service`     | app, rest                             | an internal HTTP API                                      |                            | supported                                                          |
| `mcp-service`      | app, mcp                              | an MCP server for agents                                  | app-generic-mcp            | supported                                                          |
| `app-default`      | app, rest + mcp                       | one service for people and agents                         |                            | supported                                                          |
| `crud-service`     | + db                                  | a service with its data in Postgres                       |                            | supported                                                          |
| `jobs-service`     | + db + queue + worker                 | a service with background jobs                            |                            | supported (v3 shape)                                               |
| `enqueue-only`     | + db + queue, no worker               | an API that enqueues jobs for another repo's worker       |                            | planned (v3)                                                       |
| `scheduled-worker` | worker, no queue, no api              | a scheduled sync with no API                              |                            | planned (v3): supported per the owner; needs the scheduler choice (§2.6) |
| `cli-app`          | app, cli only                         | a local command over the app's modules                    |                            | planned (v3): supported per the owner; v2 wrongly refuses it        |
| `data-service`     | app + data                            | analytics on Polars + DuckDB                              |                            | supported                                                          |
| `spa`              | web only, `web_serving: static`       | a frontend on a third-party API, served by nginx          |                            | supported (dev); prod serving planned (#85)                         |
| `ssr-app`          | web, `web_serving: ssr` (+ python app) | a server-rendered site with its own API                  |                            | deferred (owner, 2026-12-04): after `static`; with #39 for Next.js |
| `web-db`           | web + db (unbound)                    | a frontend whose server code reaches Postgres directly    |                            | supported (infrastructure only)                                    |
| `full-stack`       | app + web                             | a UI over its own API                                     |                            | supported                                                          |
| `full-stack-db`    | app (rest, mcp, cli, data) + db + web | a card-game engine with an API, MCP tools, a CLI and a UI | app-any-deck               | supported                                                          |
| `ansible-role`     | ansible                               | Mac config roles                                          | ansible-mac                | planned (#45)                                                      |
| `next-app`         | web-next                              | a Next.js site                                            |                            | planned (#39)                                                      |

## 9. Enforcement

- **In template-core:** `tests/test_model.py` and `tests/test_catalog.py` hold the (D) checks; the rendered and e2e tests hold the (B) checks. The gate is `make check` plus `make e2e`.
- **The manifest.**
  - Generated repos don't get the declarations: `layer.toml` and `lifecycles.toml` are excluded from renders, per `copier.yml`.
  - So v3 renders an owned `.template/model.json`. It is scoped to the repo's layers and holds:
    - their declarations;
    - the derived names;
    - their verbs with `when` already resolved;
    - their gates and bindings;
    - the matched profile;
    - the template version.
  - It is generated from the same declarations by the same `dk names`, and a contract test keeps it byte-identical to a fresh render.
- **`make conform`.** Generated repos run `make conform` (`dk conform`, in the core gate). It checks the repo against its manifest:
  - each owned path is present;
  - the targets match the grammar;
  - each gate is complete;
  - the rulesets equal the callers;
  - each binding is present.

  Project files and project targets are ignored. This absorbs **#26**. Hand edits to owned files are still `make drift`'s job.

- **Across the fleet.** `make fleet-pins` adds the workflow run-line check (§2.11).
- **Scorecards.** `make scorecard [TYPE=<type>] [NAME=<name>]` (`dk scorecard`) prints one row per expectation for an entity, or for every entity of a type:
  - **pass**;
  - **fail**, with the reason;
  - **waived**, with its reason and issue, read from the declaration's `waivers`.

  Waived expectations are reviewed. Further rules:
  - The contract tests fail on any unwaived failure.
  - Every `new-*` lifecycle ends with the scorecard; its skill does not call the work done until the scorecard is green.
  - `make dogfood` writes `docs/template/scorecards.md`: every entity against its type's expectations, so that gaps between peers, such as python having `test-live` and web not, can be seen at a glance.
  - Generated repos get the same report through `make conform`.
- **Generators.** `make new-stack NAME=`, `make new-service NAME=`, `make new-binding STACK= SERVICE=` and `make new-kind STACK= KIND=` write a declaration with every derived part as a stub, so that `make check` passes before any real code exists. L6 is driven by them.

## 10. Order of work

1. This document; Codex review (done, §12); the owner's review.
2. The matrix review: complete §8.3 and settle the open profiles (`cli-app`, `scheduled-worker`, `enqueue-only`). Check support, correctness, missing entity types, duplication, conflicts and docs. Codex reviews it independently.
3. v3.0.0, in PRs:
   1. declarations, `dk names`, the manifest, the glossary in `docs/template/`;
   2. contract tests with their fixes (naming, bindings, gates, kind layers #84/#86, dev-service locations, lifecycle merges);
   3. capabilities (queue), workloads, answers v3, `dk answers upgrade`, the Renovate major rule, upgrade tests;
   4. the `workflows` repo and the caller move;
   5. generators, `make conform`, the fleet check;
   6. the catalog;
   7. the release and the pilot (app-any-deck), then the fleet.

## 11. Decisions this supersedes or extends

Each becomes a new DECISIONS.md row when its PR lands.

| Adopted                                 | Change                                                                                                      |
| --------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| D106 (db is a stack)                    | db is a **service**; python × db is a binding and the runner                                                |
| D92 (one caller and ruleset per stack)  | one **gate** per layer with set-equal required checks; lifecycle workflows separate; core keeps `main.json` |
| D137 (workflows-web)                    | one `workflows` repo                                                                                        |
| D63 (make is the entrypoint)            | unchanged; generators and `dk names` / `conform` / `answers upgrade` are behind `make`                      |
| D120 (module kinds)                     | kinds declare layers, interfaces and flags per stack; halves and `STACK=` explicit                          |
| D110, D111 (worker is an interface; needs db) | `queue` is a capability with a backend; `worker` is a workload; module jobs take `QUEUE=1`              |
| D134 (web proxies to `dev:8000`)        | the proxy exists only when web uses the repo's own API (briefs/04)                                          |
| D86 (four module layers)                | the layers stay; `ports` and `adapters` are optional per kind (#86)                                         |
| D131 (the `cli` module kind)            | kept; interface pairing per kind is declared (§2.9)                                                         |
| D108 (per-module db option)             | kept; `WORKER=1` becomes `QUEUE=1` / workload-aware                                                         |
| D23 (no `_migrations`)                  | kept; the v3 upgrade is `make update` + `dk answers upgrade`, and Renovate skips template-core majors       |
| (target names, `stack.mk`, answer keys) | renamed per §5 and §6, breaking, in v3.0.0                                                                  |

## 12. Codex review (2026-12-04) and resolutions

| #   | Finding                                                                                                                   | Resolution                                                                                                                                  |
| --- | ------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | One owner per store contradicts procrastinate sharing db's Postgres                                                       | §2.5: one **runner** per database, one **author** per table namespace; autogeneration only covers the runner's own namespace                |
| 2   | `conform` has no source of truth in rendered repos                                                                        | §9: the owned `.template/model.json` manifest, rendered from the same declarations                                                          |
| 3   | The v2→v3 answer changes would be silently lost by Renovate copier PRs                                                    | §6: Renovate skips template-core majors; `make update` runs `dk answers upgrade`; per-profile v2→v3 update tests                            |
| 4   | web + db and library + db are valid today (D102), so "unsupported" would be a breaking restriction                        | §2.3: unbound services are supported (infrastructure only); the profiles are marked supported                                               |
| 5   | "Process" conflates dev containers, prod workloads and artifacts                                                          | §2.6: three entities with optional links; the python `api` runs in `dev`; web has no workload until #85                                     |
| 6   | Binding targets collide when two stacks bind one service; `example-off` doesn't exist for libraries                       | §5.2: binding verbs are `<s>-<v>-<verb>`; shared service verbs dispatch to the runner; verbs carry a `when`; renames are breaking by policy |
| 7   | Modules aren't uniform: `STACK=`, per-module flags, cli serves cli only, web has no application layer                     | §2.9: kinds are declared per stack (layers, interfaces, flags); "same name, same purpose" is (R)                                            |
| 8   | "Every top-level dir is an area or layer" is false for dotdirs and project dirs; some invariants aren't machine-checkable | §2.1/§2.10: config dirs and project files are added; invariants are marked D/B/R                                                            |
| 9   | Gate shapes differ; the core uses `main.json`; L10 has no skill                                                           | §2.11: set equality, `main.json` kept; §2.12: checklist lifecycles                                                                          |
| 10  | Catalog coverage conflicts with planned statuses; pairwise isn't proof; profile matching undefined                        | §8.2: coverage over implemented values; full lint per profile; most-specific-subset matching                                                |
| 11  | Missing concepts: seeds and reseed, per-module flags, caches vs checkout volumes, dev wiring, project targets             | §1 ownership redefined; §2.3 volume kinds and dev wiring; §2.9 module flags; §5.2 project targets                                           |
| 12  | db has no `copier.db.yml` by decision; "derived from name and type" overclaims; queue diagram inconsistent                | §2.1: `copier.<l>.yml` only when the layer asks questions; §5: paths derive, semantics are declared; §2.4 and §4: queue has no directory    |
| 13  | Supersedes D63/D92/D106/D120 without saying so; the completion gate is `make check` and `make e2e`                        | §11 and the header                                                                                                                          |

## 13. Owner decisions, 2026-12-04 (after the matrix review)

- **The next release is v3.0.0.** The v2 defects found by the matrix review (matrix-review.md P1–P8) are fixed in v3, not patched in v2.
- **Principle: support any combination that is physically possible and reasonable.** A validator refuses a combination only when it cannot work. Everything else is supported, catalogued and tested.
- **Principle: isolation.** Each layer, service, binding and module is as self-contained as possible, with minimal conditional logic in shared files and still the right amount of integration:
  - **Leaf targets are declared in isolation**, in their own layer's make file.
  - **Composite targets are discovered, not templated.** `setup`, `check`, `lint`, `test`, `audit`, `upgrade` and the rest call every layer's `<l>-<verb>` that exists, found from the layers present (for example `$(wildcard */layer.mk)` and a per-verb list each `layer.mk` appends to). The composites therefore read the same in every repo.
  - **Docs follow the same rule:** a per-layer doc, discovered and indexed, rather than Jinja conditionals inside shared docs.
  - **Contract tests check this.** They count the conditionals in shared files and fail when a layer's text appears in another layer's files.
- **Web on a third-party API** is supported, with or without a python app. There is no proxy when there is no python app, the API base is configurable, and the example works without a backend.
- **Interface-aware docs and help.** Text and smoke checks follow the chosen interfaces. Every generated repo carries a prominent link to the template's catalog, so people can see what they could add.
- **A service with no binding is first-class.** Postgres on its own can be set up and deployed. It gets docs, `make urls`, wiring into every stack's containers, and targets.
- **CLI-only, worker-only and other reasonable apps** are supported.
- **`ui` and clients.** Web, and later iOS and Android, are clients that consume interfaces. This is modelled alongside interfaces (to be designed in the B session).
- **Skills:** consistent, measured, validated and enforced. They are on the scorecard.
- **Scope:** v3 versus v4 is decided with the owner. The model questions (external backends, migration histories, API contracts, clients) get their own design session.

## 14. Owner decisions on the v3 briefs, 2026-12-08

Taken on the decision board (artifact X15FYFs2guLtJGaRbUvGco). Items marked **follow-up** are open questions on the same board.

**Standing principles (from the owner's comments):**
- **Single source of truth.** Never keep two answers or files in sync by hand. Derive one from the other (2.1).
- **CI/CD enforces everything mechanical**: drift, staleness, bad config, Renovate update completeness (4.4, 9.6). Linting enforces structural rules where it can, as well as contract tests (8.4).
- **Prove every interface with at least one real example** (7.1).
- **Setup is guided.** Setup commands print exactly what is left to do and point to the right doc (9.2).
- **Workflow docs are kept current.** The lifecycle docs give exact steps for every critical action, and the catalog's example setups stay current, as the model grows (4.1). The scorecard checks both.
- **One upgrade command for every version:** `make update VERSION=<v>`, with no version-specific targets (12.4).

**Scope (1):**
- v3 is option **a** plus building and publishing images (#17, 1.1 = c with 5.2 = b). Environments, secrets and running deploys are v4. **Follow-up F1** confirms the exact line.
- Slots reserved in v3: deploy targets, hosted providers, several migration histories (1.2).
- #68 (`tool` kind) and #20 (SECURITY.md, licence) are in v3 (1.3).

**Answers (2):**
- `api` is derived (2.1).
- `queue_backend` is an answer now (2.2).
- **An app with nothing is allowed** (2.3 = b). No special-case validator: fewer rules to misread.
- One image, with one command per workload (2.5).
- A capability with no binding stack is provisioning only (2.6).
- Scheduling: **follow-up F2**.

**Clients (3):**
- Clients are a role on stacks (3.1).
- iOS and Android are listed as planned (3.2).
- The first mobile target is **native iOS (Swift)**, based on quickr and trackr (3.3).

**Contracts (4):** `web_api: none|own|external`, a committed contract, generated types plus client plus zod, and staleness checks in v3 (4.1–4.4).

**Services and deploy (5):**
- Service verbs, wiring and docs, including `db-dump` and `db-restore` (5.1, 5.3).
- Deploy: v3 pushes images; environments wait for v4 (5.2 = b).

**Migrations (6):** the runner is `alembic` or `none` (6.1). Several histories wait for v4 (6.2); **F3** explains them.

**External backends (7):**
- **v3 builds one hosted capability** to prove the `provider` shape (7.1 = b).
- Storage is the owner's first pick (7.2). **F4** confirms storage as v3's example.

**Isolation (8):** all four (a), plus lint enforcement, and services get `layer.mk`.

**Skills and lifecycles (9):**
- The skill criteria are accepted; evals come in v4.
- `out_of_band` steps, with guided setup.
- All missing lifecycles are added.
- The rename is `module-deps`.
- The peer gaps are closed in v3.
- Self-completing updates are accepted.
- Live state: the PR fails until applied. **F5** covers an admin token so CI can apply it in v3; no fleet repo has one today.

**Static serving (10):** nginx, `web-smoke` plus a full-stack smoke, and `web_serving` as an answer.

**Friction (11):** **all of it in v3, including #83** (11.1 = b). **F6** explains what that implies.

**Mechanics (12):**
- Matching and statuses are accepted, and the manifest is produced by dogfood.
- The bootstrap is decided by a spike, under the one-command rule above.

**Follow-ups, answered 2026-12-09:**
- **F1:** the line holds. v3 = model and correctness, plus building and publishing the python and web images. Environments, secrets and running deploys are v4.
- **F2 = c:** `schedule` is its own capability. In v3 its only backend is `schedule_backend: queue` (procrastinate periodic tasks), so a scheduled worker needs queue and db for now. A `standalone` backend comes later as a new value.
- **F3, F7, F8:** the explanations were clear, and the decisions stand.
- **F4 = storage:** v3 builds hosted storage: the S3 API, MinIO as the dev stand-in, an adapter, a fake and a declared secret.
- **F5 = a:** CI converges repo settings. No suitable token exists: the fleet repos have no secrets, and the host's `gh` OAuth token is too broad to store in CI. v3 needs a dedicated credential, designed alongside the required-check shape (see below).
- **F6:** open. The owner asked for a plainer explanation.

## 15. Bindings both ways, base classes, type hierarchy (owner, 2026-12-09)

These came from reviewing the v3 matrix page (artifact QWM4FNFwo5czDCNSEGcxu5), and Fable reviewed them.

- **A binding is a stack's implementation of a contract, in one of two directions.**
  - **uses:** the stack relies on a service, a capability, or someone else's interface. Examples: python × db; web uses rest, through the generated client.
  - **provides:** the stack offers an interface. Examples: python provides rest through FastAPI and the OpenAPI contract; web provides ui.

  This replaces the one-directional binding of §2.5. Interfaces therefore get bindings too.
- **Bindings are exhaustive.** Every stack × contract pair is declared, including planned stacks:
  - `bound`;
  - `planned`;
  - `n/a`, with a reason (marked "by design" when no stack ever will).

  A test fails on an undeclared pair. The coverage row flags any contract nothing can bind.
- **Every type has a base class.** It lists what every member must declare and have: fields, parts, verbs, checks. The scorecard enforces it, the generators produce it, and the docs render it. Core satisfies the layer base class with the root as its directory.
- **The type hierarchy:**
  1. repo and answers;
  2. layers (core, stack, service, plus the client role, areas and config dirs);
  3. contracts (capability, backend and provider, interface);
  4. bindings;
  5. what a stack produces (package kind, workload, artifact, dev service, option);
  6. code inside a stack;
  7. operations (target, gate, lifecycle, lifecycle workflow, skill, scorecard);
  8. fleet (tool repo, fleet repo, ownership).
- **Corrections from the review:**
  - library + db stays unbound, with no runner.
  - `web-db` stays supported as an unbound db beside a static SPA; the browser never connects.
  - A CLI is the image's entrypoint, not a workload.
  - A hosted provider's dev stand-in (MinIO) is a dev service declared by its binding, not a service layer.
- **Open questions for the owner:**
  - Should python get a uses-binding for other teams' REST APIs, generating a client from a committed OpenAPI as web does? Today python calls other APIs from `integration` modules.
  - Is SSR a `web_serving: ssr` value of web, or the separate web-next stack (#39)?
  - Should there be one stable required check per repo, so renaming a job never blocks a PR (from the F5 discussion)?

## 16. The model as code (owner's restructure, 2026-12-09)

The owner restructured the types, and the model is now typed code: `tools/model/` (pydantic). `make model` exports it to `docs/design/template-core/model/`:
- `model.json`: every entity;
- `model.schema.json`: the model's JSON Schema;
- `types.json`: every class, abstract or concrete, with its fields and base-class rules;
- `manifests/<setup>.json`: each example setup resolved into the repo it describes.

`tests/test_model.py` keeps the model whole and the export current. Browse it in the model explorer (artifact YPXEUMLRQc4yraCBGf4erg).

**The structure:**
- **Layers:** core (provided by the infra) and stacks. A stack is an independent directory with one language and toolchain, its own verbs, a gate and lifecycles. Services (db) remain a layer type for checkout infrastructure; this is an open question below.
- **Interfaces:** one class for every contract a stack can provide or consume. This includes client apps (web-app, ios-app, android-app, docs-site) and data and messaging contracts (db, storage, queue, schedule, datasets, email, payments).
- **Ports:** a stack declares capabilities (interfaces it can provide: inbound ports) and providers (interfaces it can rely on: outbound ports). Every other interface is declared n/a with a reason, per direction, and the model refuses to build otherwise.
- **Bindings:** a capability binding is the adapter that offers an interface (FastAPI for rest). A provider binding is the adapter that relies on one (SQLAlchemy and Alembic for db).
- **Dependencies of bindings:**
  - A provider binding lists its **backends**: a service, hosted, another stack's capability (web's rest backed by python's rest), external, or local.
  - A capability binding lists its **frontends**: another stack's provider, an agent, a person, or external.
- **Folded in:**
  - The client role becomes "provides a client-app interface".
  - The docs option becomes the docs-site capability.
  - The data option becomes the datasets provider.
  - Module flags map to providers.
  - Workloads host bindings, and a workload such as api is derived when a binding it hosts is selected.
- **Answers:** a repo's answers become one structure, the `Selection`. For each stack it holds the kind, its capabilities, and its providers with the chosen backend; unbound services sit alongside. Everything else is resolved from it: layers (a service backend implies its service), workloads, artifacts, dev services, gates, lifecycles, skills, verbs and paths.

**Open questions:**
- Does `service` stay a layer type, or become just a kind of backend whose dev service lives in the core?
- Should `frontend` stay an entity, or be derived from interfaces?
- How does the per-stack `Selection` map onto copier questions?
