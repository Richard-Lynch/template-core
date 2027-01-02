# Changelog

The template's releases: `v*` tags on main (v2.2.0 to v2.7.0 on the branch `v2`, now retired). Generated repos move to one with
`make update VERSION=vX.Y.Z`. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions: [SemVer](https://semver.org). Releases before v1.2.3 are described by their tags' commits.

## [2.15.1] - 2027-01-02

Take it with `make update VERSION=v2.15.1`, or let Renovate open the pull request.

Nothing to do. A repo that ignores `.vscode/` or `.vscode/settings.json` keeps its rule: its update
pull request, which failed in `make setup`, now gets past it.

### Fixed

- `make setup` passes in a repo whose own ignore rules keep `.vscode/settings.json` out of git: a checkout without the file (CI's, after an update that brought it) has no editor environment to make or check, instead of failing with `.vscode/settings.json is gone`. The check writes nothing and the repo keeps its rule. An update run in your own checkout still replaces or removes an ignored file of yours (https://github.com/code-is-magic/template-core/issues/652): keep a copy first. (#651)

## [2.15.0] - 2027-01-01

Take it with `make update VERSION=v2.15.0`, or let Renovate open the pull request.

**Ansible collections.** Nothing to do. To have your roles run in the gate, add scenarios in
`ansible/extensions/molecule/`; `docs/template/ansible.md` says how, and how to run them on a hosted
Mac as well. Scenarios in `roles/<role>/molecule/` are left to whatever runs them today.

### Added

- The ansible stack runs the Molecule scenarios in `ansible/extensions/molecule/` as part of `make ansible-check` (`make ansible-molecule`), and `macos_ansible=true` runs them on a hosted Mac after a merge. A collection without that directory sees no change. (#629)

### Changed

- `.github/rulesets/main.json` declares `require_extra_approval_for_unattributed_changes: true`, as GitHub already has it, so `make repo-check` sees a change to it. (#628)

## [2.14.3] - 2027-01-01

Take it with `make update VERSION=v2.14.3`, or let Renovate open the pull request.

The devcontainer rebuilds for the new copier. Conflicts in `make update` work as before. If git
refuses to reapply your changes at all (a patch over about 1 GiB, say), the update now stops with
git's error; before, it reported success and your changes were lost.

### Changed

- The devcontainer has copier 9.19.2, with two security fixes; `make update` reads git's `core.fileMode` once per run. (#625)

## [2.14.2] - 2026-12-31

Take it with `make update VERSION=v2.14.2`, or let Renovate open the pull request.

Generated CI now calls the pinned code-is-magic workflows. Renovate reads the shared
project preset from the same organisation. Keep your existing repository owner and CODEOWNERS.

### Changed

- Use the code-is-magic Python and web workflows and Renovate presets for every repository, keeping project ownership unchanged. (#615)

## [2.14.1] - 2026-12-31

Take it with `make update VERSION=v2.14.1`, or let Renovate open the pull request.

**Ansible collections.** Run `make ansible-setup` after the update. Review and commit
`ansible/uv.lock` with the updated tool source. The `ansible-devkit` package now comes
from the `ansible-tools` directory of Devkit v0.12.0. The runner check name is unchanged.

### Changed

- Generated runner checks and Ansible tools now come from the same verified Devkit release as the CLI, with a separate dependency environment. (#608)

### Fixed

- Use the code-is-magic template source in the creation instructions and new project READMEs. Existing projects can keep their registered source. (#602)

## [2.14.0] - 2026-12-30

Take it with `make update VERSION=v2.14.0`, or let Renovate open the pull request.

**Before you update.** The devcontainer now needs Docker Engine 26 or newer: check
`docker version` on every machine that starts it.

**After you update.** The next `make` makes the devcontainer again, and the first checkout on a
machine downloads its Python packages once more. A stack that nobody uses for an hour stops itself
and keeps its data; the next `make` starts it. For another time, set it for the project with
`make update ARGS="-d idle_stop_minutes=120"` or for the machine with
`git config --global template-core.idleStopMinutes 120`; 0 turns it off.

A push runs no checks any more. If your project has hooks with `stages: [pre-push]`, `make lint`
and CI now run them, so a step of your own that ran that stage in CI can go.

### Added

- An unused devcontainer stack stops itself while keeping its data. Set the idle time per project or machine, or disable it. (#591)

### Changed

- Python environments now share package files across checkouts to save disk space; package files are read-only after setup. **Docker Engine 26 or newer is required.** The first checkout downloads packages once more. Remove the old `uv-cache` volume only after all older checkouts have updated. (#592)
- Git hooks add almost no time: a commit runs the quick checks (Pyrefly now among them), a push runs no hook and starts no container, and `tsc` runs in `make check` and CI only. A commit whose hooks take over 5 s says so and how to see each hook's time. A project hook with `stages: [pre-push]` runs in `make lint` (so `make check` and CI), not on a push (D228). (#593)

### Fixed

- Fetch Devkit from its code-is-magic repository in both the host launcher and the development image. The pinned commit is unchanged. (#597)

## [2.13.0] - 2026-12-30

Take it with `make update VERSION=v2.13.0`. Existing Ansible projects keep their current
installer. To fetch public collections through a private registry, follow [the reader guide](template/docs/template/ansible.md#a-shared-private-reader).
Merge the preparation update with your lock first. Protect the reader environment, verify a
manual refresh, then activate the reader in a separate update.

### Added

- A stack for an Ansible project of your own, `ansible-project`: a site play with its inventory and roles, run by hand from a machine that reaches the hosts. `make ansible-project-check`, CI's required check, resolves the inventory without connecting to it, refuses a host named in a play or role, and has Molecule converge, converge again and verify on two synthetic targets. `make add-stack STACK=ansible-project` writes an example into `automation/`; `ansible_project_root` and `ansible_project_adopt=true` take a project that is already there and write nothing in it. No deploy workflow, runner, credential or release comes with it (`docs/template/ansible-project.md`, https://github.com/Richard-Lynch/template-core/issues/497). (#565)
- Use an optional protected Ansible reader to stage verified collection archives for trusted workstations and isolated CI checks. (#584)

### Changed

- `make` targets and git hooks start their command in a running devcontainer with `docker exec` instead of `devcontainer exec`, about a second faster each; the user, directory, environment and `remoteEnv` are the same, and a case that can't be matched exactly still goes through the CLI. Run `make update`; nothing else to do. (#578)
- Nothing to do in your repo: template-core now tests that the `zizmor.yml` you receive makes `make lint` fail a workflow or action called by tag, ours as well as anyone else's, and pass the same call at its commit (https://github.com/Richard-Lynch/template-core/issues/512). (#580)
- Every file from the template now says whose it is: in its first lines, or, where a file can't carry a header (JSON, version files, module scaffolds), in the table "Files without an ownership header" of its layer's page in `docs/template/`. In a new project `make template-why` no longer calls files like `modules/common/` the template's when they are yours. An existing project gets the tables and a header line in eleven owned files (`python/astgrep/`, `python/sgconfig.yml`, the migrations package); its seeded files are left as they are, and `docs/template/core.md` says how to label them (https://github.com/Richard-Lynch/template-core/issues/515). (#581)

### Fixed

- An idle generated stack costs less: its Postgres is probed once a minute after it has started, and web and worker have no restart policy, so they no longer come back with the Docker engine without the dev container. A new `.devcontainer/supervise.sh` runs `vite` and `watchfiles`: it starts them again after a crash, and on a stop waits for them to shut down. A stopped service comes back with `make down up`; a worker whose Python process crashes under a live `watchfiles` still waits for the next change under `src/`. (#572)
- A rejection left by `make update ARGS="--conflict rej"` now fails `make lint` and the commit: `.gitignore` listed `*.rej`, which hid it from the hook that looks for it. Files like `.env.local` and `.env.production` are now ignored as `.env` is, and `.env.example` is not. A file git already tracks stays tracked; to commit another one, add a line such as `!.env.shared` at the end of `.gitignore` (https://github.com/Richard-Lynch/template-core/issues/516). (#583)

## [2.12.0] - 2026-12-30

Take it with `make update VERSION=v2.12.0`, or let Renovate open the pull request.

**Before you update.** Check your project-owned workflows for calls to this organisation’s
actions or shared workflows by tag. Replace each tag with its verified commit and retain
the tag in a comment. The workflow lint check now requires these pins.

The shorter public Galaxy timeouts apply to future runs. Existing release runs keep
their original workflow. After an upload timeout, let any pending import settle and
check the published digest before retrying the failed job. Keep the original tag.

### Changed

- The generated workflows call the shared workflows, the `devcontainer-run` action and ansible-devkit's runner guards by full commit, with the release as the comment, instead of by tag, and `zizmor.yml` no longer lets anything of our own be called by tag. **If a workflow of your own calls one of our repos by tag, `make lint` fails: write the release's commit, then the tag as a comment (`@<commit> # vX.Y.Z`).** Renovate keeps such a pin current; the template's own move with a template update (https://github.com/Richard-Lynch/template-core/issues/510). (#571)
- The devcontainer CLI version in `tools/dev.py` is now kept current by Renovate in template-core, and reaches a repo with its template update: the rendered `ignorePaths` names `tools/dev.py`, so Renovate opens no pull request for it in the repo (https://github.com/Richard-Lynch/template-core/issues/553). (#575)

### Fixed

- Renovate leaves manifests committed under `node_modules`, `bower_components` and `vendor` alone, at any depth: the rendered `ignorePaths` replaces Renovate's default list, so they were read as the project's own. Files under `tests` and `examples` are still updated. A `renovate.json` of your own with its own `ignorePaths` still replaces this list (https://github.com/Richard-Lynch/template-core/issues/552). (#564)
- Bound Galaxy publication to three minutes. If Galaxy times out, re-run the failed job for the same version to verify any upload that finished. (#567)

## [2.11.0] - 2026-12-30

Take it with `make update VERSION=v2.11.0`, or let Renovate open the pull request.
Merge any existing VS Code workspace settings, run `make setup` and use `make editor`
on the host. For updates from before v2.9.0, also follow that release's upgrade notes.

Existing Ansible sources and release destinations keep their defaults. To opt in, follow
the generated Ansible or deploy guide. Qualify the private endpoint with a trusted
reader before selecting it. Configure the protected release environment and a short-lived
OIDC publisher before enabling `publish_openartifact_ansible`. Allow enough time for
import polling and download verification within the token lifetime.

### Added

- VS Code uses each project's own locked environment, on the host and in the devcontainer, in every worktree: `.vscode/settings.json` names `<project>/.venv` for `python/` and `ansible/`, `make editor` makes it on the host, and `make setup` and `make editor-check` say which versions are there or fail. Imports of a collection's own code (`ansible_collections.<namespace>.<name>`) resolve. A repo with an Ansible project of its own names it with the new answer `ansible_project`. **If you have a `.vscode/settings.json`, merge yours with it when you update; the devcontainer is rebuilt** (https://github.com/Richard-Lynch/template-core/issues/507). (#554)
- Select an authenticated OpenArtifact Galaxy v3 endpoint for collection checks and deployments, with an explicit public Galaxy override. (#558)
- Publish the same collection archive to an OpenArtifact group independently of GitHub and Ansible Galaxy. (#559)

## [2.10.1] - 2026-12-30

Take it with `make update VERSION=v2.10.1`, or let Renovate open the pull request. A Python app
(`kind: app`) then rebuilds and redeploys its production image: the fix is in the image, and one built
before the update still has no CA certificates. A repo with the web stack runs `make setup` with the
update, which refreshes `web/pnpm-lock.yaml`. Coming from before v2.9.0, read that release's "Before
you update" below: it still applies.

### Fixed

- An app's production image has the system's CA certificates (`ca-certificates`), so its outbound HTTPS calls no longer fail with `CERTIFICATE_VERIFY_FAILED`, and it is not built without them: `make smoke` and the publishing workflow then fail. **Take the update, then rebuild and redeploy the image.** An app with a workaround of its own (`SSL_CERT_FILE`, or a derived image that installs `ca-certificates`) can drop it once the new image runs (https://github.com/Richard-Lynch/template-core/issues/401). (#548)
- A web project's `make audit` passes again: `minimatch` 11 below 11.0.25 has GHSA-p9q2-3w37-w9wr, and the fixed version was younger than the cooldown, so `web/pnpm-workspace.yaml` lets that one version (and the one new dependency it needs) through and takes it wherever an older 11 would resolve. **Take the update, then `make setup`**, which refreshes `web/pnpm-lock.yaml`. (#551)

## [2.10.0] - 2026-12-29

Take it with `make update VERSION=v2.10.0`, or let Renovate open the pull request. No repo has to do anything
first. Coming from before v2.9.0, read that release's "Before you update" below: it still applies.

### Added

- An Ansible collection with `galaxy.yml` at the repo's root can ship helpers of its own from `tools/`: name each file in `ANSIBLE_INCLUDE` in `project.mk`, and it is checked and built with the rest. Nothing changes for a repo that names none. (`docs/template/ansible.md`, "A helper in tools/") (#546)

## [2.9.0] - 2026-12-29

**Before you update.** Take it with `make update VERSION=v2.9.0`, or let Renovate open the pull request.
Some repos have something to do, though this is a minor release: until v3 every release is a 2.x.

**A Python app (`kind: app`):**

1. **It starts publishing its production image to GHCR.** Merging the update is the first push to `main`
   that does, unless it answers `publish_image=false`: `make update VERSION=v2.9.0 ARGS="-d publish_image=false"`.
2. **An app with a `.github/workflows/image.yml` of its own** meets a conflict in that file. One that
   publishes from a workflow of another name meets none, and both would publish.
3. **If the update is already in your tree, or in an automated pull request,** the entry below has the
   steps to decline it and to get back what you changed since.

**An Ansible collection:**

1. **It publishes nowhere until it says where:** `publish_github_ansible` and `publish_galaxy_ansible` are
   both off. One that sets the Actions variable `GALAXY_PUBLISH` gets the failing check `GALAXY_PUBLISH is
   retired` until it turns Galaxy on or deletes the variable. To keep both destinations:
   `make update VERSION=v2.9.0 ARGS="-d publish_galaxy_ansible=true -d publish_github_ansible=true"`, then
   `make repo-apply` on that branch before the merge, and `gh variable delete GALAXY_PUBLISH` after it.
2. **The release workflow is renamed:** `.github/workflows/ansible-release.yml` is gone, and
   `ansible-publish.yml` takes its place when a destination is on. Change anything of yours that names it.

**Any repo with a permission rule of its own** that asks before `make bootstrap` or `make module-remove`:
add `bootstrap-local`, `bootstrap-public` and `module-remove-keep-code` to it.

### Added

- **A Python app publishes its production image to GHCR on every push to `main`** (D206, https://github.com/Richard-Lynch/template-core/issues/483). **An app that published nothing starts to with this update,** from its next push to `main`. **An app with a `.github/workflows/image.yml` of its own** gets a conflict in that file: take the template's half and delete yours, or decline and keep yours. **An app that publishes from a workflow of another name** gets no conflict, so both would publish: decline until its own workflow is gone. **To decline, before you update:** from a clean tree, `make update ARGS="-d publish_image=false"` in place of a plain `make update`. **If the update is already in your tree, not committed** (with the conflict or without): `git add -A && git stash` sets it aside with anything you changed since (`git stash` alone refuses a tree with a conflict), and the same `make update ARGS="-d publish_image=false"` then takes the release without the image. What you changed since is now only in the stash: once the update is in, take each file of yours back with `git checkout stash@{0} -- <path>`, and `git stash drop` only when nothing in the stash is still wanted. **An automated update pull request** (Renovate's) has the answer on: decline before it merges, by making the update yourself from `main` with `make update VERSION=<its version> ARGS="-d publish_image=false"`, merging that and closing the automated one. What arrives: the answer `publish_image`, on by default, renders `.github/workflows/image.yml` and the host target `make python-image` (`PYTHON_IMAGE=name:tag` names the build). The `prod` stage of `python/Dockerfile` (the one `make smoke` probes) is pushed with the job's own token as `ghcr.io/<owner>/<repo>/api:sha-<commit>`, and the publishing step ends by printing that name with its digest, which is also the run's summary: the line a deploy pins. `image_platforms` chooses `linux/amd64` (the default), `linux/arm64` or both, each built on a GitHub-hosted runner of its own and joined under the one tag. A package pushed for the first time is private, whatever the repository's visibility: it inherits access from the repository it is linked to, a deploy needs a credential that may read it, and making it public is a manual step this workflow never takes. A commit's image exists whether or not its checks passed: `docs/template/python.md`, "The production image, published from `main`". A library is not asked. (#490)
- An Ansible collection chooses where its releases go: `publish_github_ansible` (a GitHub release with the tarball, `SHA256SUMS` and notes, made immutable) and `publish_galaxy_ansible` (Ansible Galaxy), both off by default and independent: one that fails never holds up the other, and running a release again finishes only what is missing. **If your repo sets the Actions variable `GALAXY_PUBLISH`, it is no longer read:** take this update with `make update ARGS='-d publish_galaxy_ansible=true -d publish_github_ansible=true'`, run `make repo-apply` before the merge, and delete the variable after it. Until then the check `GALAXY_PUBLISH is retired` fails. (`docs/template/ansible.md`) (#524)
- Generated repos get `bootstrap-local`, `bootstrap-public`, `friction-dry-run`, `release-pr-dry-run` and `module-remove-keep-code` targets. The old ARGS spellings still work. If a permission rule of your own asks before `make bootstrap` or `make module-remove`, add the new names to it too. (#534)

## [2.8.0] - 2026-12-26

**Before you update.** The update runs by itself; these are the things it can't do for you. Each one's
entry below has the details.

1. **MCP tools:** a client no longer sees the text of an unexpected error. A tool whose message has to
   reach the client must raise `ToolError` (or `ResourceError`, `PromptError`), and so must a test that
   expects that text.
2. **An app with a database:** edit `modules/common/adapters/db.py` and `main.py`, so that the app
   doesn't start without `DATABASE_URL` and its errors don't show a statement's values. First check that
   every deployment sets the variable, as a plain `postgresql://` address with the special characters in
   its password percent-encoded.
3. **Every app:** add `hide_input_in_errors=True` to each settings class of yours. An integration
   module also takes `BaseUrl` in its `settings.py`, which refuses an address that is empty, isn't http
   or https, or has an unescaped `@` after the host.
4. **A `python/conftest.py` of your own and no database:** the update shows a conflict there. Keep both
   parts.
5. **`web/package.json`:** if you took newer versions than the template's, the update can show a
   conflict there. Keep the newer ones.
6. **Checks of your own over the template's files:** `tools/dev.py` is much longer, so a linter or a
   test of yours that reads `tools/` can find something new. A ruff of your own without `preview` doesn't
   read the template's `# ruff: ignore[...]` comments and reports S108 there.
7. **A `smoke` recipe of your own in `project.mk`:** it now runs after the template's check instead of
   replacing it. If the app can't start with only `DATABASE_URL`, take the recipe out and give the app
   made-up settings in `python/smoke.toml`.
8. **Advisories you accepted in `web/pnpm-workspace.yaml`:** the template's `auditConfig` block is gone.
   Put your own under `audit.ignore`, each line ending in `# revisit YYYY-MM-DD: why`.
9. **Files not yet in git:** `make check` and `make lint` now lint them too, so one that passed can fail.

### Added

- **Runner guardrails in every repo**, no longer only with the ansible or deploy stack (D148, https://github.com/Richard-Lynch/IaaC/issues/936):
  `.github/workflows/runner-guards.yml` runs ansible-devkit's `devkit check workflow-fork-guard`
  (FORKGUARD-01/02) and `devkit check lab-triggers` (LABTRIGGER-01) on every PR and push to main,
  hosted and read-only, from ansible-devkit at the `ansible_devkit_ref` constant. It is not a
  required check, and there is nothing to do on update. A repo whose own workflows select a
  self-hosted runner gets findings to fix. (#201)
- **Per-layer docs with a generated index** (https://github.com/Richard-Lynch/template-core/issues/143,
  D150): `docs/template/README.md` (owned) lists the layers this repo has (the core, and each stack
  or service), each with a one-line summary and a link to its doc; `docs/template/core.md`, the
  core's, now covers the whole core. Each layer's doc now opens with how to work in it and its rules for agents, which moved
  out of the seeded README.md and AGENTS.md: a new repo's README.md and AGENTS.md describe only the
  core and link the index, so they stay true after `make add-stack` or `make remove-stack`. Your
  existing README.md and AGENTS.md are seeds and keep their text; to adopt the new shape, replace
  their per-stack lines and sections with a link to `docs/template/README.md`. (#204)
- **An app can get `DATABASE_URL` from a secret file, and your code can ask for the address**
  (https://github.com/Richard-Lynch/template-core/issues/246,
  https://github.com/Richard-Lynch/template-core/issues/251). Without the variable, the server, the
  worker, the migrations and the commands read `/run/secrets/DATABASE_URL`, where Docker mounts a
  service's secrets, so the password isn't in the container's environment. The variable wins, and
  with neither the app stops and names both. `app_database_url()` gives the checked address, from
  either, as SQLAlchemy's `URL`, which prints `***` for the password. `docs/template/db.md` has a
  compose example. **In an existing repo, change yours by hand if you want either:** `db.py` is yours,
  and without the edit it works as before. First make the edit for
  https://github.com/Richard-Lynch/template-core/issues/281, if you haven't: this one replaces the two
  lines it gives for `DatabaseSettings` and keeps the rest. Then, in `modules/common/adapters/db.py`,
  import `Path` from pathlib, `PydanticBaseSettingsSource` and `SecretsSettingsSource` from
  pydantic_settings, and `URL` and `make_url` from sqlalchemy. Put `SECRETS_DIR` above
  `DatabaseSettings`, replace the class's `model_config` and `database_url` with these and the method,
  add the function at the end of the file, and let `make_engine` take one (`url: str | URL`):

  ```python
  SECRETS_DIR = Path("/run/secrets")


      model_config = SettingsConfigDict(
          frozen=True,
          extra="ignore",
          hide_input_in_errors=True,
          title=f"variable DATABASE_URL or file {SECRETS_DIR / 'DATABASE_URL'}, for DatabaseSettings",
      )
      database_url: PostgresDsn = Field(validation_alias="DATABASE_URL", repr=False)

      @classmethod
      def settings_customise_sources(
          cls,
          settings_cls: type[BaseSettings],
          init_settings: PydanticBaseSettingsSource,
          env_settings: PydanticBaseSettingsSource,
          dotenv_settings: PydanticBaseSettingsSource,
          file_secret_settings: PydanticBaseSettingsSource,
      ) -> tuple[PydanticBaseSettingsSource, ...]:
          del file_secret_settings  # it warns when the directory is missing
          sources = (init_settings, env_settings, dotenv_settings)
          if "DATABASE_URL" in env_settings() or not SECRETS_DIR.is_dir():
              return sources
          return (*sources, SecretsSettingsSource(settings_cls, SECRETS_DIR, case_sensitive=True))


  def app_database_url() -> URL:
      return make_url(DatabaseSettings().sqlalchemy_url)
  ``` (#345)
- **An app has a switch that keeps its traces, metrics and logs on the machine**
  (https://github.com/Richard-Lynch/template-core/issues/284). The default is unchanged: the server
  sends them when its environment has a Logfire credential or an OTLP endpoint. To stop that for one
  environment, set `<PACKAGE>_EXPORT_TELEMETRY=false` (your package's name in capitals): the update
  brings it, with nothing to edit. **To stop it for the project, change the call in your `main.py`:**

  ```python
          observability.configure(service=SERVICE, level=settings.log_level, export_telemetry=False)
  ```

  The variable wins over the code, and a value that isn't a boolean stops the app at startup.
  `docs/template/python.md` lists everything that makes an app send. (#347)
- **One test, many times**, to hunt a flaky one: `make python-test ARGS="<test id> --count=50 -x"`, with the new dev dependency pytest-repeat. `make update` adds it to `python/uv.lock`; on a Renovate PR run `make setup`. Commit the lockfile. Web has it built in: `make web-test ARGS="<file> --repeats=50"`. (#350)
- A Claude Code hook, or any other caller that can't wait, can set `IS_HEADLESS_HOOK=1`: a make target that runs in the devcontainer, and `make up`, then fails within a few seconds with one line when the devcontainer isn't up and current, instead of starting it or building its image, which can take minutes. git's own hooks refuse the commit or push in that case. `docs/template/core.md` has an example hook. Without the variable nothing changes. (#352)
- `make run ARGS="python logs/x.py"` runs a one-off command or script in the devcontainer, from the repo's root, with the stack's own environment. A `run` target of your own in `project.mk` still wins. `docs/template/core.md` covers quoting and where scratch scripts go. (#361)
- Pass a setting from the host to a target in the devcontainer: `FORWARD_ENV += E2E_PORT` in `project.mk`, then `E2E_PORT=4173 make <target>` or `make <target> E2E_PORT=4173`. Until now the bridge dropped it without a word. An existing repo adds the line itself: `project.mk` is seeded, so an update does not change it. `docs/template/core.md` has the details. (#366)
- Give a target a secret from 1Password: `SECRET_API_KEY := op://vault/item/field` and `SECRETS_FOR_sync := API_KEY` in `project.mk`. `make sync` on the host asks `op` for it and the target has `API_KEY` in its environment for that run; the value is in no file, argument or output. CI sets the variable from its own secrets and never needs `op`; a project that declares nothing needs no 1Password. `docs/template/core.md` says what can still see a secret and what not to do. (#366)
- The MCP bridge can send your app a Bearer token: name it in `project.mk` (`SECRET_DEV_MCP_TOKEN := op://...` and `SECRETS_FOR_mcp := DEV_MCP_TOKEN`). 1Password is asked when a session first uses the app, or never if the variable is set. See docs/template/python.md. (#381)
- A project adds its own end-to-end check to a required CI job with one line in `project.mk`: `SMOKE_CHECKS += e2e` (`docs/template/core.md`). It runs after `make smoke`'s own check, or in `make check-core` in a repo without a python app. `smoke: e2e` still works, but a `smoke` recipe in `project.mk` now runs after the template's check and no longer replaces it. If yours replaced it on purpose, because the app can't start with only `DATABASE_URL`, take it out and give the app made-up settings in `python/smoke.toml` instead (`docs/template/python.md`, https://github.com/Richard-Lynch/template-core/issues/268). `make example-off` turns `web_example` off too, so no second run is needed; if yours is already off and `web_example` is still true, run `make web-example-off` once. (https://github.com/Richard-Lynch/template-core/issues/278) (#383)
- An app that can't start with only `DATABASE_URL` passes `make smoke` with made-up settings in a file of its own, `python/smoke.toml`: one table, `[made-up-settings]`, never a secret (`docs/template/python.md`). When the app doesn't get healthy, `make smoke` now says whether it exited and shows the end of its log. Both come with the new `dk`. An app that starts as it is needs no change. (https://github.com/Richard-Lynch/template-core/issues/268) (#389)

### Changed

- **`make check` in a python repo is about a third faster**
  (https://github.com/Richard-Lynch/template-core/issues/313): `make setup` compiles the
  dependencies to bytecode as it installs them. That adds about 2 seconds to an install and saves
  about 7 on every `make check` of the example app, since nothing else in the devcontainer keeps
  bytecode. The bytecode is in the venv's volume, never in the checkout. (#323)
- `docs/template/python.md` says what to do when pytest stops with `ImportPathMismatchError` naming the
  same path twice (https://github.com/Richard-Lynch/template-core/issues/295): run it again, since it
  can happen for a moment on Docker's shared folders. If it keeps failing, look for two test files
  with the same module name. (#332)
- **An app's test runs never send traces, metrics or logs**
  (https://github.com/Richard-Lynch/template-core/issues/284). Until now a run with a Logfire token or an
  OTLP endpoint in its environment did, and in CI a token also made Logfire's pytest plugin send a trace
  of the run. `python/conftest.py` stops both. It is the template's and was there only with a database;
  now every app has it. **If your app has no database and a `python/conftest.py` of its own, the update
  shows a conflict there: keep both parts.** Otherwise there is nothing to edit.

  If you look at your test runs in Logfire, this ends that: `pytest --logfire` does nothing now, and
  `<PACKAGE>_EXPORT_TELEMETRY=true` doesn't change it. In-memory exporters and Logfire's `capfire`
  fixture work as before. What still sends is told to, in code or on the command line (`--noconftest`,
  `--confcutdir`, tests outside `python/`, `opentelemetry-instrument`), except that pytest started in
  the repo's root without a path still sends a trace of the run, with `--logfire` or a Logfire token in
  CI. `docs/template/python.md` has the list. (#349)
- `docs/template/lifecycles.md` says how to create a repo in an organisation: once the copy's pull request
  is merged, `make repo-apply` with an admin token in `GH_TOKEN` makes the rulesets live. (#370)
- Opening a Claude Code session no longer starts the devcontainer and the app for the MCP server in `.mcp.json`. If the app is up, its tools are there at once; if not, the server has one tool, `connect_app`, which starts it, and then the app's tools appear in the same session. A slow or failed step (Docker, an image build, the app's start) is named in an answer within 25 seconds, instead of a server that hangs. (#381)
- The placeholder for where 1Password keeps a secret is written `op://<vault>/<item>/<field>` in
  `project.mk`, `make/bridge.mk`, `tools/dev.py` and `docs/template/core.md`, so a scanner for secret
  references finds none in a generated repo (D188). Your own `project.mk` is seeded: change its
  comment by hand if a disclosure gate reads the repo. (#386)
- The core's make targets (`setup-core`, `lint-core`, `update`, `drift`, `add-stack`, ...) are in
  `make/core.mk`, no longer in the root `Makefile`, which now holds only the composites. The targets,
  the `STACK_*` lists and `<stack>/stack.mk` keep their names, so a `project.mk` needs no change. (#476)
- How to add Renovate rules of your own is in `docs/template/core.md`, so every repo has it; until now it was
  in the ansible stack's doc alone. A `renovate.json` that extends the template's `renovate.json5` comes
  last and wins. One without that `extends` turns the template's config off: add it. (#478)
- **devkit-core v0.10.1** (aab33ed): dk v0.9.0's api-check scope (`[tool.devkit]` api scope and
  declared breaks, #119), v0.9.1's fragment commands, which run without a
  `.copier-answers.yml`, and v0.10.0's made-up settings and log for `make smoke`
  (https://github.com/Richard-Lynch/template-core/issues/268). `make friction` now files in the
  template-core that the repo was rendered from (`_src_path` in `.copier-answers.yml`), whoever owns
  it. A repo rendered from a directory, or from a template under another name, is refused with
  `_src_path is not template-core on GitHub`: file the issue by hand in the template's repo. A repo
  rendered from `gh:Richard-Lynch/template-core` sees no change. The dev image rebuilds onto it on
  the next `make`. v0.10.1 changes only how template-core itself
  is released. (#480)

### Fixed

- **A checkout without db or web makes no Docker network**
  (https://github.com/Richard-Lynch/template-core/issues/193, D147): its lone `dev` service runs on
  Docker's default bridge, so parallel worktrees no longer use up the daemon's ~31 address pools
  ("all predefined address pools have been fully subnetted"). `tools/dev.py` removes the network
  such a checkout made before, the first time it takes the project down (the update itself triggers
  that: compose.yaml changed). With db or web, each checkout keeps one network. (#200)
- `make bootstrap` waits for every CI run on the first commit (each workflow a push to main starts, and any run that starts while it waits) and fails naming each run that failed, timed out or never started; an image-cache push that ghcr denied is rerun once, and a library's first `release` run that fails before PyPI is set up is a named warning. (#270)
- **A migration made by `make db-revision` no longer fails the spelling check**
  (https://github.com/Richard-Lynch/template-core/issues/234): typos read a misspelling in about 1 in
  40 of Alembic's random revision ids. `typos.base.toml` now skips a 12-hex-digit id, alone or at the
  start of a file name; the words around it are still checked. If your `_typos.toml` has its own
  pattern for these ids, you can delete it. (#322)
- **The devcontainer stops in a second or two instead of ten, and no longer collects zombies**
  (https://github.com/Richard-Lynch/template-core/issues/313,
  https://github.com/Richard-Lynch/template-core/issues/300): `dev`, the app's `worker` and web's
  Vite service run under Docker's init (`init: true`), which passes the stop signal on and reaps
  orphaned processes. Postgres is unchanged and still shuts down cleanly. Nothing to do: the next
  `make` on the host recreates the container, and its volumes are kept. (#323)
- The web tests no longer fail on a busy machine: a test may take 30 seconds (Vitest's default is 5), and findBy, waitFor and expect.poll wait up to 6 (1). Limits you set in web/vite.config.ts, or in a setup file of your own, still win. (#328)
- A web hook (ESLint, Prettier, tsc, the lockfile) that fails now ends with its exit status, the signal if one ended it, whether the kernel killed something for lack of memory meanwhile, and the command. Before, a tool that was killed showed only `exit code: 1`, which looked like a lint error with no message. (#330)
- **`make bootstrap ARGS=--public` checks which email address it would publish** (https://github.com/Richard-Lynch/template-core/issues/217): it used to commit with whatever address git had and push it to the public repo, where it can't be taken back. It now stops before anything is published (and before the first commit, when git already has such an address then) unless the author and committer of every commit in the branch's history have a GitHub noreply address, and prints what to do: the commands that give this repo your noreply address or, when the address is also in earlier commits, how to rewrite that history first. To publish another address on purpose, use `ARGS="--public --publish-email"`. A re-run that pushes to a repo that is already public is checked too, with or without `--public`. The push no longer takes tags along, and a first private bootstrap is otherwise unchanged. (#334)
- `.gitignore` lists `/.claude/worktrees/`, where Claude Code's agents work, so the main checkout stays clean beside them and `make release-pr` and `make update` no longer refuse to run. (#348)
- `make check` and `make lint` now lint files not yet added to git, in every layer the template owns, so a new file or a stack just added fails the gate instead of the commit. A new file with an error that passed before now fails; git's index is not touched. If a layer of your own calls `prek run --all-files`, call `python3 make/prek_lint.py <directory>/` instead: until then `make lint` warns when that layer has new files. (#348)
- **Running some of the tests no longer fails on the coverage floor.** With `ARGS`, `make python-test ARGS="-k <name>"` and `make web-test ARGS="src/App.test.tsx"` pass when the tests they run pass, and the last line says that the floor was not applied. Without `ARGS` it is, and in `make check` always. `make web-test` with a `-t` that matches no test now fails. A test of your own that compares the whole command a host `make` forwards to the devcontainer (`make -n`) now sees one more item, `TYPED_GOALS=...`, when more than one goal is typed or `make` runs inside another `make`, as it does in `make check`. (#350)
- A `git push` now prints its checks' report on stderr, beside git's `failed to push some refs`, and a refused one adds a line that points up to it; before, the report was on stdout, and a client that showed only stderr named no step. The python and web docs now say that a commit is not type-checked, only a push is: run `make check` before handing on a commit you have not pushed. (#351)
- **`make python-test` leaves no coverage files behind** (https://github.com/Richard-Lynch/template-core/issues/214): a run stopped early (`-x`, Ctrl-C) left the data files of its workers and subprocesses. Each run of `python-test` and `test-on` now keeps them in a temporary directory of its own and removes it, so two runs at once no longer delete each other's data. The combined `/tmp/.coverage` goes too: for a report to browse, use `ARGS="--cov-report=html"`; to add up several runs, give each of them `--cov-append`. A test that measures coverage in a process with a trimmed environment has to pass `COVERAGE_FILE` on, and files from pytest run without make aren't covered. Files already in `python/` stay until you delete them. (#354)
- **The spelling check accepts "unparented"** (https://github.com/Richard-Lynch/template-core/issues/265), as in an issue with no parent. If your `_typos.toml` lists the word, you can delete it there. (#354)
- A library's `make check-core` no longer needs a GitHub login on an untouched checkout of main (https://github.com/Richard-Lynch/template-core/issues/321): with a detached HEAD, `make python-fragments` asked GitHub for a pull request before it looked for a change. In CI, and when there is anything to check, it still does. Nothing to do. (#355)
- Stopping a `make` target on the host (Ctrl-C, `kill`, `timeout`, a closed terminal) now stops what it runs in the devcontainer too: a server and its reloader, a test run and its workers. They get the same signal and 10 seconds to end, and `make` returns when they have, or says that something may still run. An interrupted commit or push stops its checks, and a `.mcp.json` start that fails leaves no server behind. `kill -9` still does, and a program that both detaches itself and clears its environment is missed: `make down` stops what is left. (#356)
- When a hook of `make check` or `make lint` fixes a tracked file, the failed run now names the file and says to look and run it again; `make help` and the docs say to run `make fix` first, and that `make urls` needs `make up` first. (#361)
- **`tests/test_worker.py` passes the format check for a long package name too** (https://github.com/Richard-Lynch/template-core/pull/373). With the `worker` interface, a package name of 24 characters or more made `make lint` fail in a file that is the template's. The update brings the fix, with nothing to change by hand. (#373)
- **An app with a database, no example and no migration yet passes its own gate** (https://github.com/Richard-Lynch/template-core/issues/255). `tests/test_migrations.py` expected the version table in the SQL of `alembic upgrade --sql`, which is empty until there is a revision. With revisions the test asks for more than before: each one has to be in the SQL. An app that adds the stack later passes too: the tests ask for `sessions().bind_engine()` in its `main.py` only from its first revision on. (#387)
- **`make example-off` no longer breaks the other databases that ran the example's migration** (https://github.com/Richard-Lynch/template-core/issues/238). They stopped at `Can't locate revision identified by 'hello0001'`. Now the next `alembic upgrade` (`make db-migrate`, or a deployment's own) removes the example's stamp and its table `hello_echoes`, with its rows. It says so, with the number of rows. If the table's columns are no longer the example's, or something of yours depends on the table, it stays. **If you ran `make example-off` before, this update repairs those databases too**: take it, then migrate them as usual. If you added revisions of your own to replace `hello0001`, keep them until every database is past them. If a revision of yours builds on the example's, `make example-off` now keeps the example's revision and says so. SQL from `alembic upgrade --sql` doesn't include the removal. (#387)
- **Two test runs at once no longer drop each other's databases** (https://github.com/Richard-Lynch/template-core/issues/236). Every database a run makes (the tests' own, and those of `tests/test_migrations.py` and `tests/test_worker.py`) now has a random name, `test_<16 hex digits>_<label>`, whatever the package is called. A killed run still leaves its databases behind, and the next run drops them, never one in use. The update brings it, with nothing to change by hand. If your `tests/conftest.py` overrides `database_url` to get a name per run, you can delete that. Databases that killed runs left under the old names (`<database>_test_gw0`, `empty_gw0`, `migrations_gw0`, `reset_gw0`) stay until you drop them or run `make clean`. (#387)
- A Docker that doesn't answer no longer makes `make` and the git hooks wait for ever: after 60 seconds without an answer they stop with one line that says so, also when it falls silent while the devcontainer starts, and leave nothing behind that waits. A slow start, such as the first image build, has no limit and prints a line a minute. (#388)
- `make`, the git hooks and `.mcp.json`'s server on a host whose `python3` is too old or missing now say which version they found and which they need, instead of a bare SyntaxError in `tools/dev.py`. (#388)
- The python stack (an app): `tests/test_telemetry.py` imports `get_logger` from `opentelemetry.logs`, since OpenTelemetry 1.46 deprecates `opentelemetry._logs` and the warning failed the tests (https://github.com/Richard-Lynch/template-core/issues/472). The dev group asks for `opentelemetry-api>=1.46`; `make update` brings both. (#474)

### Security

- **A database error no longer lists the values the statement was run with**
  (https://github.com/Richard-Lynch/template-core/issues/286): SQLAlchemy added them to the error's
  text (`[parameters: ...]`), so a log line or an answer that showed the error showed them too. The
  engines the template makes now set `hide_parameters=True`. **In an existing repo, change yours by
  hand:** `modules/common/adapters/db.py` is yours, so the update brings only the migrations' and the
  tests' engines. In its `make_engine`, write
  `create_async_engine(url, pool_pre_ping=True, hide_parameters=True)`. Postgres's own message can
  still quote a value (a unique violation's `DETAIL` line, say): `docs/template/db.md` lists where. (#336)
- **A new app no longer starts without `DATABASE_URL`**
  (https://github.com/Richard-Lynch/template-core/issues/281). The setting had a default, the
  development database with its password, so a deployment that forgot the variable started normally
  and failed at its first request, or reached whatever answered at that name. Now the server, the
  worker and the migrations stop when they start, with an error that names the variable; `--help` and
  `version` still work without it. An address that SQLAlchemy or libpq can't read, or in which they
  read different passwords, stops them too, and these errors don't show it. A mistyped address that
  both read alike may still show part of the password in a connection error. **In an existing repo,
  change yours by hand:** `db.py` and `main.py` are yours, and the update changes nothing until you
  do. First check that every deployment sets `DATABASE_URL`, with `%`, `/`, `?`, `#`, `@` and `,` in
  the password percent-encoded (`%25`, `%2F`, `%3F`, `%23`, `%40`, `%2C`). Another driver
  (`postgresql+asyncpg://`) and a query option only psycopg knows (`?autocommit=true`) are now
  refused. Then, in `modules/common/adapters/db.py`, import `Field` from pydantic, `suppress` from
  contextlib and `conninfo_to_dict` from psycopg.conninfo, change these two lines of
  `DatabaseSettings`, and replace `database_url()` and `sessions()`:

  ```python
      model_config = SettingsConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)
      database_url: PostgresDsn = Field(validation_alias="DATABASE_URL")


  def database_url(libpq_url: str) -> str:
      url = libpq_url.replace("postgresql://", "postgresql+psycopg://", 1)
      with suppress(Exception):  # its text may hold the password
          engine = make_engine(url)
          _, ours = engine.dialect.create_connect_args(engine.url)
          libpqs = conninfo_to_dict(url.replace("+psycopg", "", 1))
          if ours.get("password") == libpqs.get("password"):
              return url
      msg = "DATABASE_URL is not an address this app can use"
      raise ValueError(msg)


  class AppSessions(async_sessionmaker[AsyncSession]):
      def bind_engine(self) -> None:
          if self.kw["bind"] is None:
              self.configure(bind=make_engine(DatabaseSettings().sqlalchemy_url))

      def __call__(self, **options: object) -> AsyncSession:
          self.bind_engine()
          return super().__call__(**options)


  @functools.cache
  def sessions() -> AppSessions:
      return AppSessions(expire_on_commit=False)
  ```

  In `main.py`, import `sessions` from that file and make `sessions().bind_engine()` the first line of
  `lifespan`. `tests/test_migrations.py` then starts the server without the variable and fails if it
  runs; until you change `db.py` it is skipped. (#339)
- **The worker's log no longer shows a job's arguments**
  (https://github.com/Richard-Lynch/template-core/issues/337). procrastinate wrote them on the line of
  every job that failed and, at info and debug level, on nearly every line about a job, in the app that
  defers it too. The lines stay, with the job's name, ID, status, duration and error. The update does
  this for an existing repo (`observability.py`), with nothing to change by hand. To see a job's
  arguments, look up its ID in the `procrastinate_jobs` table. `Job.call_string` and
  `Job.log_context()` leave them out in your own code too: use `job.task_kwargs`. An error's own
  message and a task's return value are still logged, so pass a job an ID rather than the data:
  `docs/template/python.md` says more. (#342)
- **`make web-audit` accepts no advisory any more** (https://github.com/Richard-Lynch/template-core/issues/228): the four exceptions for cross-spawn and minimatch are gone, since the fixed versions are past the cooldown. If `make web-audit` names either package after the update, your `web/pnpm-lock.yaml` still holds an old version: run `make web-upgrade` and commit the lockfile. (#346)
- When an answer doesn't validate, an integration's error also names the wrong fields, still without a
  value (https://github.com/Richard-Lynch/template-core/issues/360). The rest of that fix came with
  v2.6.3, with its change by hand to the ids of an existing integration module. (#362)
- **An integration's remaining failures no longer show a URL or a password**
  (https://github.com/Richard-Lynch/template-core/issues/365). A request that fails in a task group
  inside `translate` now raises one of the port's errors, not a group with the full URL in it; a group
  is left only if something else failed too (a bug), with the port's error beside it. An answer that
  can't be decoded, too many redirects and a URL that can't be requested are the port's base error, and
  an id that can't be sent is its not-found error. `make_client` refuses a mistyped base URL, which
  could show part of its password, with an error that doesn't quote it. **It also refuses two kinds
  that worked before:** one that isn't `http` or `https` (an empty one still works in `make_client`),
  and one with an unescaped `@` after the host: write it as `%40`. **In an existing integration
  module, change `settings.py` by hand,** so that a mistyped base URL stops the app at startup: import
  `BaseUrl` from `outbound.http`, write `base_url: BaseUrl` for `base_url: str` (not if yours may be
  empty: `BaseUrl` refuses that), and add `hide_input_in_errors=True` to `model_config`. Without that
  last one, the message for a missing credential prints the base URL, password included. With it, the
  message, the traceback and the logs don't; a Logfire span or `logfire.exception()` that records the
  error still has the value in the error's data, so don't read settings inside one. (#367)
- **A wrong or missing setting no longer shows other settings' values**
  (https://github.com/Richard-Lynch/template-core/issues/368). When one variable was missing, the
  error that stops the app printed everything the app's `Settings` had read, a credential of yours
  included, also one typed `SecretStr`; for a wrong value it printed that value. A new app's error
  names the setting and what is wrong with it, and `tests/test_app.py` fails for any settings class in
  the app that would show more. **In an existing repo, change yours by hand:** `settings.py` is yours,
  so in `src/<package>/settings.py` add `hide_input_in_errors=True,` to `SettingsConfigDict(...)`, and
  do the same in every other class of yours that inherits from `BaseSettings`. Logfire still records
  the value in the error's data if you read settings inside a span; the template doesn't. (#371)
- **An MCP client no longer gets the text of an unexpected error**
  (https://github.com/Richard-Lynch/template-core/issues/233), which can hold a database URL, a query
  or a record. It now sees only `Error calling tool 'x'`, and the server's log has the full error.
  The update does this for an existing repo, for the root server and every module's: the owned
  `module.py` changes FastMCP's default, so there is nothing to add to your servers, and FastMCP's
  startup warning about a server without `mask_error_details` goes away. **Check two things:** a tool
  that relied on, say, a `ValueError`'s message reaching the client must raise `ToolError` (or
  `ResourceError`, `PromptError`) instead, as must a test that expects that text; and a server you
  create before `module.py` is imported isn't covered. A server that sets `mask_error_details` itself
  keeps its choice, and so does `FASTMCP_MASK_ERROR_DETAILS`. `docs/template/python.md` lists what can
  still pass. (#478)

## [2.7.0] - 2026-12-26

Take it with `make update VERSION=v2.7.0` (Renovate opens the PR). A repo with the `deploy` stack
changes (below). One with the python stack gets one more case in `tests/test_outbound.py`, which
checks that an integration's error logs without the URL or the answer (#462); nothing else changes
for it. **Before you take it, check your workflows:** if a job of yours has
`runs-on: ${{ matrix.os }}` or a runner of its own, change it to a literal GitHub-hosted label first,
or `make deploy-units` fails (under Changed). The new answer `deploy_service` is off by default:
without it `cd.yml` stays as it is.

Tagged on the maintenance branch `v2`, like v2.6.3. Its commit has the `full run` status from the
branch's own CI.

### Added

- The `deploy` stack: with the new answer `deploy_service: true`, `cd.yml` asks a deploy service of yours to deploy, through a runner without credentials, and deploys nothing itself (`docs/template/deploy.md`, A deploy service). Off by default, which leaves `cd.yml` as it is. (#464)

### Changed

- The `deploy` stack: `make deploy-units` fails when any job but `cd.yml`'s deploy asks for something else than a literal GitHub-hosted label (https://github.com/Richard-Lynch/template-core/issues/449). Until now an expression, a runner group and a bare `self-hosted` got past it. **If a workflow of yours has `runs-on: ${{ matrix.os }}` or a runner of its own, change it before you take this release:** the check has no exceptions, except a job that calls a reusable workflow, which is not judged. (#464)

## [2.6.3] - 2026-12-26

**Take it if your app logs errors:** until now the log of an error held the value of every local
variable, passwords and tokens among them. `make update VERSION=v2.6.3` (Renovate opens the PR) stops
that, but cleans no log you already have: the first entry says what to do about those. An app with an
integration changes its ids by hand (the second entry). A repo with neither the python nor the
`deploy` stack has nothing to gain from it.

Tagged on the maintenance branch `v2`, like v2.6.2. Its commit has the `full run` status from the
branch's own CI.

### Fixed

- **An app's log no longer shows local variables when it logs an error** (https://github.com/Richard-Lynch/template-core/issues/224). Until now a logged error listed the value of every local variable in every frame of its trace, in the JSON log, on the console and in what went to Logfire, for the app, its commands and the worker. A password, token or personal data held in a local variable was written there in clear, and `raise ... from None` did not prevent it. **Take this update if your app logs errors, and treat the logs you already have as holding secrets:** the update does not clean them. Find out who can read them, delete what you don't need, and replace any credential that appears in them. The trace keeps its files, lines, functions and message. The update does this for an existing repo (`observability.py`, `module.py`, `worker.py`). structlog you configure yourself is left as it is: pass `show_locals=False` to your own formatter, and use `structlog.configure()`, since `configure_once()` now only warns. A script or migration that logs errors should import `observability` first. **One optional line by hand:** `cli.py` is yours, and a command that crashes already hides them with Typer 0.23 or later (the template asks for 0.29). To say so whatever the version, write `app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)`. `docs/template/python.md` lists what can still show a value. (#460)
- An integration's errors no longer quote the URL or the answer, and an id of `.` or `..` can't change the path (https://github.com/Richard-Lynch/template-core/issues/456). `translate`'s messages have the method, the host and the status or kind of failure; the update brings this. The original error is in `__context__`, no longer in `__cause__`. **In an existing integration module, change the ids by hand:** in `adapters/http.py`, import `path_segment` from `outbound.http` and write `{path_segment(item_id, ERRORS)}` for `{quote(item_id, safe='')}`. An empty id, `.` and `..` are then the port's not-found error, and no request is made. So that its tests check this, take the id test in `contract.py` and `vendor` in `test_contract.py` from `python/scaffold/integration/tests/`. (#458)
- The `deploy` stack: `deploy/cd.py`'s git reads the checkout's own repository only. (#457)

## [2.6.2] - 2026-12-26

Only a repo with the `deploy` stack changes: take it with `make update VERSION=v2.6.2` (Renovate opens
the PR). The others have nothing to gain from it. Before you take it, set `require_last_push_approval`
in the ruleset that wants the approval on `main`, or every deploy is refused.

Tagged on the maintenance branch `v2`, like v2.6.1. Its commit has the `full run` status from the
branch's own CI.

### Changed

- The `deploy` stack: CD also stops, before it reads a secret, unless the rule on `main` that wants an approval has `require_last_push_approval`, so nobody can push to a pull request, approve that push and deploy it alone (https://github.com/Richard-Lynch/template-core/issues/447). **Set it in your organisation's or repo's ruleset before you take this release, or every deploy is refused** (`docs/template/deploy.md`, Who can deploy). (#448)

### Fixed

- The `deploy` stack: a deploy no longer offers the keys of an SSH agent, such as your own in 1Password's (https://github.com/Richard-Lynch/template-core/issues/452). `ANSIBLE_PRIVATE_KEY_FILE` therefore has to be a private key without a passphrase; one that only your agent could open no longer works. (#448)

## [2.6.1] - 2026-12-25

Only a repo with the `deploy` stack changes: take it with `make update VERSION=v2.6.1` (Renovate opens
the PR). The others have nothing to gain from it.

Tagged on the maintenance branch `v2`, like v2.6.0. Its commit has the `full run` status from the
branch's own CI.

### Fixed

- The `deploy` stack: two forms of an `op` answer that a deploy on GitHub Actions printed in clear are masked now: each part of a comma-separated answer (`op item get x --fields a,b`), also of a single quoted value with a comma in it, and a value that is quoted twice, such as `to_json` of JSON. (#450)
- The `deploy` stack: `docs/template/deploy.md` was wrong about the runner group. GitHub documents the limit of a group to one workflow for Enterprise Cloud alone. **On the Team plan and on a personal account, leave CD off**: there the hook alone stands between a pushed branch and the runner, which is not enough for credentials that reach every host. (#450)

## [2.6.0] - 2026-12-25

Take it with `make update VERSION=v2.6.0` (Renovate opens the PR). A repo that does not add the new
stack gets a safer `make/bridge.mk` and `tools/dev.py`, and nothing in its rulesets changes.

Like v2.5.0 this release is tagged on the maintenance branch `v2`, not on main, whose next release is
v3.0.0. Its commit has the `full run` status from the branch's own CI.

### Added

- A new stack, `deploy`: Ansible in `deploy/` that deploys to real hosts on every merge (https://github.com/Richard-Lynch/template-core/issues/374). `deploy/deploy.toml` says what deploys on its own; a merge previews, applies, runs again without changes and proves each unit it touches, dev before prod, on a self-hosted runner that no other workflow may use. It is off until the repo sets the Actions variable `DEPLOY_FROM`. Add it with `make add-stack STACK=deploy`, then read `docs/template/deploy.md`. (#438)
- The new stack's secrets: a deploy on GitHub Actions no longer prints diffs, and prints what `op` answered as `***`. Every run gives its plays a private directory, `DEPLOY_TMP`, and removes it at the end, also after a failure or a signal; `OP_CREDENTIALS_CACHE_FILE` names a file in it for the credentials cache of `richard_lynch.common.onepassword_cached`. **CD stops, before it reads a secret, unless the rules on `main` want an approval that a new push dismisses**: add that rule first (`docs/template/deploy.md`, Who can deploy). (#444)

### Changed

- In every repo, `make` targets that run on the host (`bootstrap`, `repo-apply`, `friction`, `release-pr`) now take `ARGS` and `FILE` through the environment, so nothing in a value is run; quotes in them work as before, but a default for one in `project.mk` that names another variable now arrives unexpanded. (#438)

## [2.5.0] - 2026-12-25

Take it with `make update VERSION=v2.5.0` (Renovate opens the PR). Every repo gets the renamed weekly
check, the new workflows-python tag, `docs/template/core.md` and one new answer, `ask_targets: []`. A
collection with `release_app_id` runs `make repo-apply` on main after the merge.

One rendered file changes its name (`drift.yml`, below); nothing else is removed. Like v2.4.0 this
release is tagged on the maintenance branch `v2`, not on main, whose next release is v3.0.0. Its commit
has the `full run` status from the branch's own CI.

### Added

- `ask_targets`, a list of make targets that Claude Code asks about before it runs them (https://github.com/Richard-Lynch/template-core/issues/425): `make update ARGS="-d ask_targets=[deploy]"`. Empty by default, which changes nothing. `docs/template/core.md`, which is new, says what the prompt can't catch. (#436)
- `docs/template/core.md` shows how a repo exempts identifiers that gitleaks takes for API keys, by their shape and in one file only, in a `.gitleaks.toml` of its own (https://github.com/Richard-Lynch/template-core/issues/432). The scan itself is unchanged. (#436)

### Changed

- The weekly drift check is now `.github/workflows/template-drift.yml`, so a repo can have a `drift.yml` of its own, as workflows-python does (https://github.com/Richard-Lynch/template-core/issues/423). `make update` removes the old file. If you had replaced the template's `drift.yml` with a workflow of your own, the update removes that too: restore it with `git checkout HEAD -- .github/workflows/drift.yml` before you commit. (#436)

### Fixed

- The core check passes in a repo whose name starts with a dot, such as `.github` (https://github.com/Richard-Lynch/template-core/issues/422): the shared workflows are workflows-python v4.0.1, or v4.0.2 for a repo in the organisation. (#436)
- `make` and the git hooks no longer take a second devcontainer of the same folder (`.devcontainer/<name>/`) for the template's own and fail with "Dev container not found" (https://github.com/Richard-Lynch/template-core/issues/424). Such a second one still joins the checkout's compose project: `docs/template/core.md` says where to put it instead. (#436)

### Security

- With `admin_bypass: false` a repo's admins can no longer create a release tag by hand: `release-tag-creation` names the release App alone (https://github.com/Richard-Lynch/template-core/issues/437). A repo that wants them to answers `admin_bypass: true`. Run `make repo-apply` on `main` after the update. (#439)

## [2.4.0] - 2026-12-25

Take it with `make update VERSION=v2.4.0` (Renovate opens the PR). A repo without the ansible stack
gets a safer `make repo-apply` (`make/bridge.mk`, `tools/dev.py`), its line in `lifecycles.md`, a line
in the `template-update` skill and one new answer, `admin_bypass: false`; its rulesets stay as they are.

A collection, in this order:

- Take the update beside its old workflows, with the answers that keep its rules (`release_app_id`,
  `admin_bypass`) and a file for any other ruleset of its own, and merge it. `make ansible-test` may ask
  you to move the modules' unit tests to `tests/unit/plugins/modules/` and
  `tests/unit/plugins/module_utils/`: on 3.11, ansible-test runs no others.
- On main, `make repo-apply`. It stops at each ruleset that no file declares: name it with
  `--delete-ruleset` if the template's replaces it. The template's checks, `disclosure gate` among them,
  are required from here on, so a PR that was open needs a new commit for them to run.
- Then remove the old workflows in a PR of its own.

This release is tagged on the maintenance branch `v2` (v2.3.1 plus these changes), not on main, whose
next release is v3.0.0. Its commit has the `full run` status from the branch's own CI, which renders
every combination and runs every end-to-end test.

### Added

- Ansible: the required check `disclosure gate` (`ansible-disclose.yml`) judges a pull request with `main`'s workflow, scanner, pins and exemptions, so a pull request can no longer turn its own disclosure gate off (https://github.com/Richard-Lynch/template-core/issues/382). When you take this release, merge the update first and run `make repo-apply` after it: GitHub can only run the workflow once it is on `main`. (#427)
- A collection's gate tests it on the Pythons of the hosts it manages: `make ansible-sanity` runs ansible-test's compile and import tests, and `make ansible-test` the unit tests, on 3.11, 3.12 and 3.13 beside the devcontainer's 3.14. A module that a host's older Python cannot parse or import now fails the gate: fix the module. Another list is `ANSIBLE_PYTHONS` in `project.mk` (`docs/template/ansible.md`). (#421)

### Fixed

- **`make repo-apply` no longer deletes a ruleset it doesn't know** (https://github.com/Richard-Lynch/template-core/issues/408): it stops, with nothing changed, when GitHub has one that no file in `.github/rulesets/` declares. `ARGS="--delete-ruleset <name>"` deletes it, printing its JSON first. Two new questions declare the rules of a repo that comes from ansible-devkit: `release_app_id` (only that GitHub App and the admins create release tags) and `admin_bypass` (the admins may bypass the rulesets; off by default). (#429)

## [2.3.1] - 2026-12-25

Take it with `make update VERSION=v2.3.1` (Renovate opens the PR). A repo without the ansible stack
gets two changed files, `.devcontainer/Dockerfile` (shellcheck) and `tools/dev.py` (the pin check);
its dev container is rebuilt once.

**shellcheck now really runs, so scripts that passed may fail.** In a collection `make ansible-sanity`
checks its `*.sh` files; known so far: ansible-collection-gaming's `dst-shard.sh` (SC2329, where an
ignore of SC2317 becomes unnecessary) and ansible-collection-monitoring's `wan-egress-ip-metrics.sh`
(SC2337). In every repo actionlint checks the `run:` scripts of workflows. Fix the script.

A collection, after taking it:

- Before `make repo-apply`, commit any ruleset of its own (such as `release-tag-creation`, bypass
  actors included) as a file in `.github/rulesets/`: repo-apply deletes those no file declares.
- A `renovate.json` of its own extends `github><owner>/<repo>:renovate.json5` and keeps its
  `packageRules`; `docs/template/ansible.md` shows it.

This release is tagged on the maintenance branch `v2` (v2.3.0 plus these changes), not on main, whose
next release is v3.0.0. Its commit has the `full run` status from the branch's own CI, which renders
every combination and runs every end-to-end test.

### Fixed

- A collection's release can no longer leave a version on Galaxy without its tag: `ansible-release.yml` checks Galaxy and its key, creates the tag, and only then uploads. In a repo whose rules restrict who creates release tags, the App those rules let through does it: `RELEASE_APP_ID` and `RELEASE_APP_PRIVATE_KEY` in the release environment (`docs/template/ansible.md`). That environment is now `release`, not `galaxy`, as in the collections that release through ansible-devkit: run `make repo-apply`, after committing any ruleset of the repo's own to `.github/rulesets/` (it deletes those no file declares), and if you have set `GALAXY_API_KEY` in `galaxy`, set it in `release`. (#412)
- `make ansible-build` packs only the files git tracks. It also took new files that `.gitignore` does not name, so a local `.env`, key or notes file in the checkout went into the Galaxy tarball. CI builds from a clean checkout: its releases were not affected. (#416)
- A repo's own Renovate rules have a documented place: a `renovate.json` that extends the template's `renovate.json5`, so the repo's `packageRules` come last and win, and the template's own config still applies (`docs/template/ansible.md` in a repo with the ansible stack). A repo that has a `renovate.json` without that `extends` turns the template's config off: add it. (#415)
- The devcontainer has `shellcheck`, which two gates were skipping without failing (https://github.com/Richard-Lynch/template-core/issues/397). `make ansible-sanity` now checks a collection's `*.sh` files, and fails when ansible-test skips a test because its program is not installed. In every repo, actionlint (`make lint`) now checks the `run:` scripts of your workflows too, so a script of your own may get a finding: fix the script. (#406)

### Security

- **The devkit-core pin is proven before it runs** (https://github.com/Richard-Lynch/template-core/issues/203): GitHub serves a fork's commits through the original repo's URL, so a commit pinned in `.devcontainer/Dockerfile` could have been a fork's. `tools/dev.py` now asks devkit-core that the commit is its release tag's before it builds or starts the dev container, or runs `dk` on the host, and stops if it isn't. An unedited pin needs no change. The first `make` with a new pin needs the network once; the answer is kept in `~/.cache/template-core/devkit-verified`. (#407)

## [2.3.0] - 2026-12-25

Take it with `make update VERSION=v2.3.0` (Renovate opens the PR). A repo without the ansible stack
gets one change: `ARGS=` on the sub-makes in `Makefile` and its stacks' `stack.mk`. If this update
is given `ARGS="-d ..."`, the recipe that takes it is still the old one: when it ends in a pytest
error, the files are updated, and `make check` by itself is the gate.

To add an Ansible collection: `make add-stack STACK=ansible` on a clean tree, then
`docs/template/ansible.md`; after merging, `make repo-apply`.

This release is tagged on the maintenance branch `v2` (v2.2.0 plus these changes), not on main,
whose next release is v3.0.0. Its commit has the `full run` status from the branch's own CI, which
renders every combination and runs every end-to-end test.

### Added

- An ansible stack: `stacks` takes `ansible`, which puts an Ansible collection in `ansible/` (or beside one kept at the repo's root, with `ANSIBLE_COLLECTION := .` in `project.mk`) with its gate and its release to Galaxy. `make ansible-check` is its one required check: ansible-lint, ansible-devkit's static gates, `ansible-test sanity` and `units` on each of `ANSIBLE_CORE_VERSIONS`, and the Galaxy build; `make check-core` gains its disclosure gate. `ansible-release.yml` publishes `galaxy.yml`'s version once, and only when the repo sets the variable `GALAXY_PUBLISH`. Add it with `make add-stack STACK=ansible`; a repo without it renders as before. Details: `docs/template/ansible.md`. Backported from main (https://github.com/Richard-Lynch/template-core/pull/380, https://github.com/Richard-Lynch/template-core/pull/386, https://github.com/Richard-Lynch/template-core/pull/391). (#399)

### Fixed

- `make update ARGS=...` no longer ends in an error after a good update (https://github.com/Richard-Lynch/template-core/issues/189): `ARGS` went on to the gate's pytest, which then ran no tests. Every recipe that runs the gate or setup again (`update`, `regenerate`, `upgrade`, `example-off`, `web-example-off`) clears it. The update that takes this release still runs the old recipe: if it fails in pytest, run `make check` by itself. (#398)

## [2.2.0] - 2026-12-24

Take it with `make update VERSION=v2.2.0` (Renovate opens the PR). A repo with the default answers
gets no change but two new keys in `.copier-answers.yml` (`repo_owner`, `codeowners`).

A repo that moved to the organisation code-is-magic runs, once:

```sh
make update VERSION=v2.2.0 ARGS="-d repo_owner=code-is-magic -d codeowners=@code-is-magic/maintainers"
```

Pass both answers: `codeowners` is stored, so it does not follow a later change of `repo_owner`.
REPO.md is a seed, so its `owner:` line stays as it is: edit it by hand. `make bootstrap` still
creates a new repo under your own account whatever `repo_owner` says.

This release is tagged on the maintenance branch `v2` (v2.1.0 plus this change), not on main, whose
next release is v3.0.0. Its commit has the `full run` status from the branch's own CI, which
renders every combination and runs every end-to-end test.

### Added

- A repo names the account it lives under with `repo_owner` (default `Richard-Lynch`) and its code owner with `codeowners` (default `@Richard-Lynch`, or `@<repo_owner>/maintainers` elsewhere). A repo in the organisation code-is-magic (`repo_owner: code-is-magic`) also calls the organisation's copies of the shared workflows at their own tags, extends its Renovate preset and trusts its tags in `zizmor.yml`, all from that one answer; a repo with the defaults renders as before. A repo that moves runs `make update ARGS="-d repo_owner=code-is-magic -d codeowners=@code-is-magic/maintainers"` once. (#394)

## [2.1.0] - 2026-12-13

Take it with `make update VERSION=v2.1.0` (Renovate opens the PR). Then, once, in the repo:

1. After `make update` (or on Renovate's copier PR's branch), run `make docs-index` again and
   commit REPO.md: dk v0.8's `make lint` fails until REPO.md has its required-checks table
   (`<!-- dk:checks -->`), which this inserts after the index. The `dk docs index` inside
   `make update` still runs the old dk of the running container; the next `make` rebuilds the
   devcontainer onto the new one (it also brings `gh`, which the fragments check needs in CI).
   Then `make repo-apply` on the host: a library's settings declare the `no-changelog` label.
2. Python libraries, to switch to changelog fragments (D143): add the seed
   `python/changelog.d/README.md`, with `make update ARGS="-d reseed=[python]"` (it writes the
   python seeds that are missing, so it also restores one you deleted) or by copying it from a
   fresh render. Without it the fragments check stays off.
   `python/CHANGELOG.md` is a seed, so it keeps its old header: edit it by hand if you like (the
   new text says PRs add fragments and `make release-pr` writes the sections). Existing entries
   stay as they are.
3. A library PR that takes this release itself changes template-owned files (and may change
   `pyproject.toml`'s `[project]`): label it `no-changelog`, or add a fragment.
4. From then on, a PR that changes the package adds a fragment (`make fragment TYPE=fixed
   TEXT="..."`) instead of bumping `[project].version` or adding a CHANGELOG section, and a
   release is `make release-pr` on the host, then merging that PR.

### Added

- **REPO.md lists the required checks** (#116, D141): the `dk:checks` block (each required status
  check, its ruleset, workflow and the make target that runs it locally) is generated by
  `make docs-index` and checked by `make lint`.
- **drift.yml's `rulesets` job** (#116, D142): weekly (and on demand), with the workflow's
  read-only token, it compares GitHub's rulesets with `.github/rulesets/` and fails on a required
  check that never reported on main's newest commit. It reports only: `make repo-apply` fixes it.
- **Changelog fragments and the release PR for python libraries** (#117, D143, D144):
  `python/changelog.d/` (seeded README), `make fragment TYPE= TEXT=`, `make release-pr` (host), and
  the fragments check in `make check-core`. A library's core workflow re-runs on label changes, and
  Renovate's PRs carry the `no-changelog` label, which a library's `repo-settings.json` declares
  (`make repo-apply` creates it). Lifecycle L16 and the `template-release` skill.
- **`gh` in the dev image** (D145): pinned by version and per-architecture sha256. In CI the
  fragments check finds the PR of the merge commit under test through it, with the gate's token.
- **workflows-python v4.0.0, and the CI callers grant `pull-requests: read`** (D145): v4's gate
  job asks for it (the fragments check reads a private repo's PR), and a reusable job may hold no
  more than its caller grants, so `core.yml` and `python.yml` grant it in this same release. A repo
  whose own workflows call workflows-python v4 must grant it there too.

### Changed

- **devkit-core v0.8.1** (94823e3): `dk repo checks`, `dk repo check --rulesets-only --contexts`,
  the REPO.md checks block, and `dk release fragment|prepare|pr|check-fragments` (which finds the
  PR through gh in the devcontainer CI job).
- **Node toolchain** updated (#112, Renovate).

### Fixed

- The worker and worker-ping wait until procrastinate's migrations reach its head, so a worker
  started mid-migration no longer crashes (#105, #135).

## [2.0.5] - 2026-12-05

Take it with `make update VERSION=v2.0.5` (Renovate opens the PR), then `make setup` once: the
worker now waits for the marker `make setup` writes, so until then it does not start.

### Fixed

- **The compose worker could stay down after `make setup`** (#76): it started as soon as its
  console script appeared, which uv writes partway through `uv sync`, so it could crash on a
  package not yet installed, and watchfiles never restarts a child that exits by itself.
  `make setup` now marks the end of the sync (`/opt/venv/.synced`) and the worker waits for it.

## [2.0.4] - 2026-12-05

Take it with `make update VERSION=v2.0.4` (Renovate opens the PR).

### Fixed

- **`make api-check` failed in every repo whose last release tag has its package under
  `python/src`** (devkit-core v0.7.1): griffe resolved the search path against the tag's root, so
  dk v0.7.0 raised ModuleNotFoundError. Found by agent-sessions.

## [2.0.3] - 2026-12-05

Take it with `make update VERSION=v2.0.3` (Renovate opens the PR). Take it before Renovate's next
devkit-core bump: from v0.7.0 dk installs only from `python/`, which this release's Dockerfile and
`tools/dev.py` name.

### Changed

- **devkit-core v0.7.0, installed from `#subdirectory=python`** (D140): devkit-core moved onto
  template-core v2, so its package lives in `python/`. The dev image and `tools/dev.py dk` install
  it from there.

### Fixed

- **A library's `release.yml` never published** (#98): `build.yml` uploaded only `notes`, so
  `testpypi` failed with "Artifact not found for name: dist". workflows-python v3.2.1 uploads the
  built sdist and wheel as `dist`; `workflows_ref` moves to it. A new test reads `build.yml` at
  the pinned tag and fails if it does not upload every artifact `release.yml` downloads.
- **`make smoke` for an app with the db stack** (#80, devkit-core v0.6.2): the prod container joins
  this checkout's compose network with the devcontainer's `DATABASE_URL`, so an app that opens its
  pool at startup gets healthy.
- **`make web-audit` failed on two new advisories** (GHSA-w3gc-668g-rf8f, cross-spawn, Windows
  only; GHSA-3924-r96c-gp9w, minimatch, low): both fixes are still inside the cooldown, so both are
  accepted until 2026-12-08 with the two before them (the dated ignore list).

## [2.0.2] - 2026-12-04

The last of #36's live run, and the first tool release through the whole chain (AC8). Take it
with `make update VERSION=v2.0.2` (Renovate opens the PR).

### Changed

- **devkit-core v0.6.1** (#92, Renovate): `make add-stack` and `make remove-stack` end by naming
  the next steps: commit the lockfile the first `make check` writes, and `make repo-apply` (after
  merging an add; from the PR's branch for a remove).
- **A template update that changes `.github/rulesets/` needs `make repo-apply` before its PR can
  merge** (L4, F3, F4; the `template-update` skill): GitHub keeps requiring the old checks until
  then. Found regenerating app-any-deck across the major (#36).

### Fixed

- **`make web-audit` failed on a new cross-spawn advisory** (GHSA-m6qr-m48x-3xhh, Windows only,
  fixed by the cross-spawn 7.1.0 still inside the cooldown): accepted beside GHSA-ghv9-86vm-4v8m
  until 2026-12-08 (D135's dated ignore list).

## [2.0.1] - 2026-12-04

Found by running every lifecycle live on a generated repo (#36). Take it with
`make update VERSION=v2.0.1`.

### Fixed

- **A repo without the python app could not build its devcontainer in CI** (D139): a library,
  core-only or web-only repo has no devcontainer feature, and GitHub's runners refuse the
  featureless build ("additional privileges requested: --allow=fs.read=..."). Every repo now has
  the docker-outside-of-docker feature, its `devcontainer-lock.json` and the direct docker socket.

### Changed

- **Stack rulesets follow add-stack and remove-stack** (L3, L9b; the `template-stack` skill): after
  `make remove-stack`, run `make repo-apply` from the PR's branch, or the PR waits on the removed
  stack's required checks; after merging `make add-stack`, `make repo-apply` makes its ruleset live.
  `make add-stack STACK=web` leaves `web/pnpm-lock.yaml` to commit after the first `make check`.

## [2.0.0] - 2026-12-03

The template-core v2 lift (epic #12): one breaking major after v1.2.3 (Q27, no v1.x steps). The
design is [docs/design/template-core/](docs/design/template-core/); the decisions are
[DECISIONS.md](DECISIONS.md) D69 onwards.

### Upgrading from v1

**Every path moves, so regenerate rather than update.** On a clean tree, take a fresh copy of
v2.0.0 beside the repo (`uvx copier copy --vcs-ref v2.0.0 gh:Richard-Lynch/template-core <dir>`
with the old answers), move your code into the new layout (the stack's code under `python/`, each
module's code into its hex layers), then `make check`; the fleet's `F3` row ("Adopt an existing
repo") is the checklist. From v2.0.0 on, `make regenerate` and `make update` take later releases.

### Changed (breaking)

- **Renamed** `template-python-app` → `template-core` (OD-1, L10).
- **Layered stacks** (D69 onwards): the core sits at the repo root; each stack is a plain
  directory (`python/`, `db/`, `web/`) with its own questions, `stack.mk`, services and docs. The
  `stacks` question picks them; `make add-stack STACK=` and `make remove-stack STACK=` change them
  later (L3, L9b; `dk stack`, D94).
- **Behaviour lives in devkit-core's `dk`**, pinned in the dev image (D82): help, docs, modules,
  deps, smoke, API checks, releases and `repo check|apply` (on the host through uvx, OD-9).
  Generated repos keep only `make/bridge.mk` and `tools/dev.py` of the old tooling.
- **Hex modules:** `domain < ports < application < adapters` plus `modules/common` (Q28), with
  async ports, import rules generated from each `MODULE.md`'s `depends_on`, and
  `make deps` / `make deps-sync` (L11).
- **Ownership model** (plan §3): every rendered path is owned, seeded, example or project. Owned
  files follow the template; seeds are written once; the `hello` example sits behind
  `python_example` and `make example-off` (L9c).
- **A compose devcontainer** per checkout, its project named from `.env`, rebuilt by a config-hash
  guard; `make clean` removes everything the checkout made (L9d).
- **CI per stack:** `core.yml` plus one caller per stack (`python.yml`, `web.yml`) on
  workflows-python v3.2.0 / workflows-web v1.0.0, pinned by exact tag; one GitHub ruleset per
  stack (`main.json`, `ci-<stack>.json`), so removing a stack removes its required checks (D92).

### Added

- **The db stack** (#15): Postgres in compose, SQLAlchemy + Alembic for python apps, migrations as
  L13 (`make db-revision`, `db-migrate`, `db-downgrade`, `db-reset`).
- **Workers** (#16): procrastinate jobs on the db stack's Postgres.
- **The web stack** (#34): React + TypeScript + Vite with hex modules and workflows-web CI.
- **Module kinds** (`make module KIND=`): `feature`, `integration` (D116), `cli` (D131).
- **Lifecycles L1–L15** from `lifecycles.toml`, each behind a make target with a skill and tests
  (#24, D95, D96): `make bootstrap` (L1), `make release` (L8), `make drift`, and the fleet's F1–F9
  (`make fleet-status`, `fleet-pins`, `fleet-clean`, `regenerate`; #41).
- **Self-describing docs** (REPO.md, PURPOSE.md, MODULE.md) checked by `dk docs check` and indexed
  by `make docs-index` (L12).
- **The friction loop** (#40): `make template-why FILE=`, `make friction`, `make friction-triage`.
- **Security:** gitleaks in the hooks and over the full history in CI (#18, #27), CODEOWNERS (#19),
  Renovate `ignorePaths` rendered from each repo's owned files (D93).

### Fixed

- **The #33 hook fix** (v1.2.3) carries over: hooks bridge into the committing checkout.
- `project.mk` host targets reach the bridge (D119); the docker socket is reached directly and a
  lost exit status never passes (#50); devcontainer git never prunes other worktrees (#64).

### Notes for apps already on a pre-release v2 commit

- **Integration modules** (`make module KIND=integration`, D116) over an owned `outbound` package,
  which now holds `make_client`. An app from before keeps its seeded
  `common/adapters/http.py` and `tests/modules/common/test_http.py`; they still pass the gate beside
  the owned copy (tested). Nothing to do. To keep one copy, switch your imports to
  `<package>.outbound.http` and delete those two files.
- **Module commands** (D130, #69): with `cli` in `interfaces`, a feature module has
  `adapters/cli.py`, a Typer sub-app the app's `cli.py` mounts as `<app> <module> <command>`
  (hello: `<app> hello echo --text Ada`). The owned `module.py` gains a `cli` field, so **an app
  with `cli` must act**: the seeded `cli.py` is never overwritten, so copy its `mount(app,
  build_modules())`, its `mount` and `logs_to_stderr` from the template's
  `template/python/src/{{ package_name }}/cli.py.jinja` (and the seeded `tests/test_cli.py`'s new
  test); give each of your modules' `build_module()` a
  `cli=` (a `build_cli` like hello's, or `typer.Typer()` for none yet); and pass `cli=typer.Typer()`
  in the seeded `tests/test_app.py`'s `a_module`. An app without `cli` has nothing to do.
- **Command-only modules** (D131, #70): `make module KIND=cli NAME=ops` (apps with `cli`) renders
  a module whose only interface is its commands, `<app> ops <command>`. In an app with `cli`, the
  owned `module.py` makes `router` and `mcp` optional (`None`), so **before adding one**, an
  existing app copies from the template the `None` checks of `main.py` (`build_mcp_server` and the
  router loop) and of `tests/test_app.py` (its MCP-instructions, pairing and prefix tests), which
  are seeds: the template's `template/python/src/{{ package_name }}/main.py.jinja` and
  `template/python/tests/test_app.py.jinja` show them.
- **Host targets in project.mk** (D119): `HOST_TARGETS += x` there now runs `x` on the host; keep
  the devcontainer targets inside project.mk's `ifeq ($(IN_DEVCONTAINER),1)`.

## [1.2.3] - 2026-11-30

### Fixed

- **Hooks could silently check nothing (#33). Update every generated repo:**
  `make update VERSION=v1.2.3`. A commit or push from a git worktree could run no hooks at all:
  every hook reported `(no files to check) Skipped` and the commit went through, lint- and
  type-failing code included. When Claude Code creates a worktree it points the shared
  `core.hooksPath` at the main checkout's `.githooks`, and the hooks bridged into the checkout they
  were installed in rather than the one committing, so prek checked the main checkout's (empty)
  index. Hooks now bridge into the checkout git runs them in. CI's gate was never affected.
- `git commit -a` and `git commit <paths>` on the host no longer fail with
  `Unable to create '.../index.lock': File exists`. `tools/dev.py run` now forwards git's
  per-invocation environment (`GIT_INDEX_FILE`, `GIT_DIR` and the rest of an explicit list) into
  the devcontainer, so the hooks check the index git is committing.
