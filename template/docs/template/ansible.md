# The ansible stack (template-core)

<!-- managed by template-core: updated with the template; put your own notes elsewhere in docs/. -->

How the ansible stack (`ansible/`: one Ansible collection) is checked, built and released.

## Running it

- The collection is `ansible/`: `galaxy.yml` (its namespace, name, **version** and dependencies),
  `meta/runtime.yml`, `roles/`, `plugins/`, `tests/unit/`. All of it is yours.
- `make setup` installs the tools (ansible-core, ansible-lint, ansible-devkit) from `ansible/uv.lock` into their
  own venv (commit the lock, like `python/uv.lock`). `make ansible-add ARGS="--dev <tool>"` adds
  one; `make ansible-upgrade` moves them inside the cooldown.
- In the editor, your collection's own imports (`ansible_collections.<namespace>.<name>...`) lead to
  the files in the collection: `make setup`, and `make editor` on the host, link them into the
  environment. Run it again after you rename the collection or add its first `plugins/`. A collection
  that `galaxy.yml` depends on is not installed there, so an import of one is reported as missing.
- `make ansible-check` (part of `make check`, and CI's one ansible job) is:

  | Target | What runs |
  | --- | --- |
  | `make ansible-lint` | ansible-lint with your `.ansible-lint` |
  | `make ansible-gates` | ansible-devkit's static checks of roles, plugins and molecule scenarios (below) |
  | `make ansible-sanity` | `ansible-test sanity` on each ansible-core it tests, and its compile and import tests on the managed hosts' Pythons (your `tests/sanity/ignore-*.txt` apply) |
  | `make ansible-test` | `ansible-test units` over `tests/unit/` on each of them and on those Pythons; nothing without it |
  | `make ansible-molecule` | every scenario in `extensions/molecule/`: converge, a second converge that must change nothing, verify (below); nothing without one |
  | `make ansible-build` | the collection's tarball and its `SHA256SUMS` into `ansible/dist/`, installed once outside the checkout |
  | `make ansible-release-notes` | `CHANGELOG.md` has the section of `galaxy.yml`'s version |

- ansible-test only works inside `ansible_collections/<namespace>/<name>/`, so each target runs on
  a copy of the files git knows (tracked, and new files it does not ignore) under
  `/tmp/ansible-workspace`, with the collections `galaxy.yml` depends on installed beside it from
  the selected collection source (the build needs none of them). A file `.gitignore` lists is not checked and not built. `make ansible-build` takes tracked
  files only: `git add` a new role to build it, and a stray local file never reaches the tarball.
- The checks run on the devcontainer's Python, and what runs on a managed host on that host's too
  (below). ansible-lint, the gates and the build use the locked
  tools; sanity and the unit tests run on the ansible-core versions of `ANSIBLE_CORE_VERSIONS`, each
  laid over the locked tools at its newest patch release (inside the cooldown, not in `uv.lock`).

- ansible-test skips a sanity test whose program is not installed, with only a warning. Here that
  fails `make ansible-sanity`. The devcontainer has `shellcheck`, for your `*.sh` files; it has no
  PowerShell, which a `*.ps1` file needs.

## Choosing the collection server

For `registry_ansible=active` follow [the shared reader](#a-shared-private-reader).
The environment options below apply to the default and preparation modes only.
Run `make ansible-check` with the selected environment. The checks use the dependency ranges
in this collection’s `galaxy.yml`. Publishing and Renovate use their existing settings.

**S1 · Default.** Leave the three variables below unset to keep the current installer and cache.
To use OpenArtifact, export `OPENARTIFACT_ANSIBLE_URL` with the approved HTTPS address
`https://HOST/repos/NAME/api/`. Give the trusted process a short-lived, read-only
`OPENARTIFACT_ANSIBLE_TOKEN` through its environment. Keep credentials out of command lines,
project files and logs. The host bridge passes both values to the requested check over a pipe.
Only run it on code you trust, including the devcontainer and all targets a composite check runs.

**S2 · Routing.** Setting the address selects OpenArtifact. Set
`ANSIBLE_COLLECTION_SOURCE=openartifact` to require it even if the address goes missing.
The installer uses one server, a clean home and a separate installation directory for each
server. Missing credentials, a missing collection or a digest mismatch fail the install. Ansible
follows links in server metadata, so qualify the HTTPS route first. Require same-origin links,
no redirects and the complete dependency tree, including transitive dependencies.

**S3 · CI.** The shared PR checks take no reader credentials. Never give a fork or PR job
the token, an authenticated proxy, or permission to issue a reader identity. In a trusted job
map repository or organisation variables of the same names into the step environment and
obtain a short-lived token separately. The supplied reusable checks do not yet perform that
exchange. Native Galaxy cannot add arbitrary access headers. Where a separate trusted job
provides a disposable local relay, explicitly select `openartifact` with
`http://127.0.0.1:PORT/<32 lowercase hex digits>/repos/NAME/api/` and no token in the client.
Use an isolated runner, random path per run, upstream TLS and a read-only relay restricted to
one repository. Keep every returned link on that relay, refuse redirects, suppress request
logs and discard the workspace with the run. Installed Galaxy metadata can contain the path.

**S4 · Rollback.** For an explicit public install set `ANSIBLE_COLLECTION_SOURCE=galaxy`.
The installer uses public Galaxy alone without the OpenArtifact token. For GitHub recovery,
unset all three variables and follow the project's verified snapshot procedure. Match the
reviewed lock and SHA-256 manifest to the exact release archives, verify the complete set,
install offline with dependency checks and verify installed names and versions before use.
A project must supply that staging step and its reviewed hashes. No download failure selects
another server or a GitHub snapshot automatically.

## A shared private reader

**R1 · Prepare.** For public collection dependencies only, set `registry_ansible=prepare`
and `registry_url_ansible=https://HOST/repos/GROUP/api/` through `make update`. The address
and policy names are visible in the generated project. Archive names and digests belong in
`ansible/collections.lock.json` in the consumer repository. For each direct and transitive
dependency record the exact version selected from the ranges in `galaxy.yml` and the
SHA-256 of the original tarball. Review each against its independent source. For example,
replace the placeholder before committing this entry.

```json
{"collections":[{"name":"ansible.posix","version":"2.1.0","sha256":"<64 lowercase hex digits>"}]}
```

Merge the preparation update before enabling checks. It installs the reader workflow on
main without changing the current gate. Use the organisation's existing policy process to
restrict the `registry-read` environment to main, deliver its dedicated `OA_ACCESS_ID`
and `OA_ACCESS_SECRET` and verify the reader trust. The policy is
`estate-<collection>-read`, the audience is `openartifact-estate-<collection>-read`.
Bind it to the repository identity, owner, exact reader on main, GitHub-hosted runner,
environment and main push, monthly schedule or manual dispatch. Only allow ten-minute reads on the private group
and its required members. Keep the publisher separate.

**R2 · Activate.** Once R1 is proven, run `make ansible-prefetch` on a trusted host
in preparation mode. `make update ARGS="-d registry_ansible=active"` also prefetches
before entering the container so the first gate can run with an empty cache.
Remove temporary project-specific installers. On a trusted host, set
`OPENARTIFACT_READ_VAULT` and `OPENARTIFACT_READ_ITEM` to the vault and title of the
approved read-only API Credential item. Never export the registry token. Run
`make ansible-prefetch` before the first gate after changing configuration, then
`make ansible-check`. The host bridge fetches missing originals before ordinary
checks. The installer verifies all hashes again and checks the requirements offline.
Review code before invoking the host bridge. Use CI for untrusted changes.
When replacing a lock, move the previous `logs/registry-openartifact` aside first.
A mismatching cache stops the gate.

**R3 · Hosted checks.** In preparation mode run `make ansible-refresh` from a trusted
checkout after binding the reader. A manual refresh also requires HTTP 403 on an upload
request containing no file. Wait for the main workflow to finish before activating.
In active mode each main push and a monthly refresh fetch the originals from OpenArtifact.
Only publish dependencies suitable for disclosure to every project reader.
The main check requires the fresh run for its commit. Same-repository PRs can use verified
originals retained for 45 days by lock digest. Each check verifies the bytes again offline.

After changing versions, a writer runs `make ansible-refresh PR=123` for the open PR number
then reruns the failed check. The main reader checks the PR source and reads its lock as data.
It accepts only public names already reviewed on main. For a new dependency name, return to
preparation with a working independent installer, approve the new lock and repeat activation.
An expired artifact needs a refresh. A failed read never falls back automatically.

**R4 · Recovery.** Use `make check ANSIBLE_LOCK_SOURCE=galaxy` for an explicit direct
public installation where every required version exists with the locked digest. For GitHub recovery, first
place the complete reviewed set of original release tarballs into an empty
`logs/registry-github/`, then run `make check ANSIBLE_LOCK_SOURCE=github`.
This selection only affects the locked collection. A deploy stack keeps its own installer.
A GitHub source tree or repackaged collection can have a different digest.
Do not relax the lock on a mismatch. To withdraw the private check, return the answer
to `prepare` and verify a working independent route before retiring credentials.


## The Pythons of the managed hosts

A module runs on the managed host's Python, which is older than the devcontainer's. `ANSIBLE_PYTHONS`
in `ansible/stack.mk` lists them: 3.11 (Debian 12), 3.12 (Ubuntu 24.04) and 3.13 (Debian 13). On each,
`make ansible-sanity` runs ansible-test's `compile` and `import` tests and `make ansible-test` runs
the unit tests. On one that ansible-core's controller does not support (3.11), ansible-test runs only the
tests in `tests/unit/plugins/modules/` and `tests/unit/plugins/module_utils/`, whatever the others test: put
your modules' tests there. `make ansible-test` fails when a collection with modules has unit tests and all
are beside `tests/unit/plugins/`. The other sanity tests give the same answer on every Python and run once.
uv installs the interpreters when a check first needs them.

If your collection manages a host with another Python, set the whole list in `project.mk`
(`ANSIBLE_PYTHONS := 3.9 3.11 3.12 3.13`). ansible-test refuses a version its ansible-core does not support.
A `python_requires` in your `tests/config.yml` narrows all of this: `controller` leaves the older ones out.

## Running the roles: Molecule scenarios

`make ansible-molecule` runs each `extensions/molecule/<scenario>/` with the collection under its own
name. Every scenario needs `molecule.yml`, `converge.yml` and `verify.yml`; one without them fails, and so
does a step that ran no task on a target.
The example converges the `hello` role on two targets with different inputs. Both are the machine that
runs the check, and each writes to a directory that is removed afterwards. Write yours the same way: the
devcontainer has no Docker for a scenario to start targets in. Molecule is not in `uv.lock`: the newest
release of the major version `ANSIBLE_MOLECULE` (`ansible/stack.mk`) inside the cooldown is used.
Scenarios elsewhere, such as `roles/<role>/molecule/`, are not run by this target.

**On a Mac.** `make update ARGS="-d macos_ansible=true"` adds `ansible-macos.yml`, which runs the same
target on a GitHub-hosted Mac after a merge that touches the collection, or by hand
(`gh workflow run ansible-macos.yml`). It never runs on a pull request and is no required check, as a
private repo pays about ten times a Linux minute for it. It stops after 10 minutes. It does not work with
`registry_ansible=active`, whose dependencies it can't read.

The devcontainer and the Mac run every scenario, with one exception: one called `macos-<name>` runs on a
Mac only, for a role that needs one. The gate says that it did not run it, so turn `macos_ansible` on for
it. On your own Mac such a scenario changes that Mac: leave those to the hosted one, which is thrown away.

## The static gates and the disclosure gate

Both use [Devkit's Ansible tools](https://github.com/code-is-magic/devkit-core/tree/main/ansible-tools).
The package retains the name `ansible-devkit`. The template pins the same Devkit release
as the development image and records the commit in `ansible/uv.lock`. After an update
review the lock diff and run `make ansible-check` and `make ansible-disclose`.

- `make ansible-gates` runs its checks of Ansible content: guards that cannot fire
  (`silent-guards`), a rendered credential that `--diff` would print (`diff-leak`), a molecule
  `verify.yml` that never runs (`molecule-verify`), undeclared or unpinned dependencies
  (`dependencies`), and `inventory-strict`, `rootfs-seal`, `vendored-secrets`,
  `agent-tree-writes`, `no-tracked-ignored`, `defaults-resolved`, `regex-anchors`. A finding names
  its rule. Run `devkit check --list` in the Ansible environment to see the checks. A
  collection with more to tell them (a directory on a target that an agent can write, the script
  that selects molecule scenarios, a baseline of dependency findings) says so in a `devkit.toml`
  beside `galaxy.yml`, which then replaces the defaults in `ansible/collection.py` (`DEVKIT_TOML`).
  Each check is run by name, so a `[checks] skip` list in that file is not read.
- `make ansible-disclose` is part of `make check-core` (CI's core job, which has every commit). It
  reads what the branch adds to `main`, commit messages and authors included, and fails on a
  private address, a device's MAC, an email address outside the reserved example names, a SteamID
  or an `op://` reference with a real vault's name. Write examples with the reserved ones:
  `192.0.2.10`, `user@example.com`, `op://<vault>/<item>/<field>`. A fixture that has to break a
  rule is exempted in `.disclose-allow` at the repo's root (`<rule> <path glob> <reason>`), which
  is read as `main` has it: the exemption merges in its own PR first.
- The required check `disclosure gate` (`ansible-disclose.yml`) is the same gate again, as `main` has
  it: the workflow, the scanner, its lock and the exemptions all come from `main`, and the PR's commits
  are only read. So a PR that edits any of them is still judged by the old ones. It holds against a fork
  and against an edit in the PR, not against someone with write access who means to get past it: a workflow
  of theirs, on any branch, can report a check of the same name.
- **The first time a repo gets that workflow**, GitHub cannot run it before it is on `main`. Merge that
  PR first and run `make repo-apply` after it, not before. A PR that was open by then needs a new
  commit, or an edit of its title, for the check to run.
- The gate reads each new commit's author and committer too. A GitHub noreply address
  (`<id>+<login>@users.noreply.github.com`) passes; any other real address fails every PR, so set
  `git config user.email` to your noreply address before the first commit.

## Moving to another ansible-core

`ANSIBLE_CORE_VERSIONS` in `ansible/stack.mk` is the list sanity and the unit tests run on. It
holds one version: the one the collection's callers run. To move to the next, expand and contract:

1. **Expand.** Add the new version beside the old in `project.mk`, one line:
   `ANSIBLE_CORE_VERSIONS := 2.21 2.22`. Sanity and the unit tests now run on both, in the same
   required job.
2. Fix what the new version finds; move the callers to it.
3. **Contract.** When no caller runs the old version, drop it: `ANSIBLE_CORE_VERSIONS := 2.22`.
   Delete the line once the template's own default is that version.

## Releasing

A release is a merged change to `version` in `galaxy.yml`. Choose destinations independently. Each starts disabled.

| Answer | What a release does |
| --- | --- |
| `publish_github_ansible` | a GitHub release of the tag, with the tarball, `SHA256SUMS` and the changelog section |
| `publish_galaxy_ansible` | the same tarball on Ansible Galaxy |
| `publish_openartifact_ansible` | the same tarball through an OpenArtifact group to its hosted deploy target |

With all three off there is no workflow that publishes: a pull request still builds the collection and installs
the result, and nothing is published. For a collection used by its own operators, GitHub alone is
enough and needs no Galaxy account. Add Galaxy when others are to find it there or depend on it by name.

**To release:** in one PR, change `version` and add its `## [x.y.z]` section to `CHANGELOG.md` (the
release's notes; the gate fails without it). On the push to main, `ansible-publish.yml` runs:

1. `build` asks whether this commit releases the version: yes if the version's tag does not exist, or
   is at this commit. An ordinary merge, with an unchanged version, stops here. It builds the tarball in
   the devcontainer, with no secret.
2. `tag` creates the tag: `v<version>`, or `ansible-v<version>` in a repo that also releases a python
   library. If GitHub refuses it, nothing is published.
3. `publish-github`, `publish-galaxy` and `publish-openartifact` run side by side when selected.
   One destination can finish and be used while another fails or waits for an import.
4. `immutable-release` checks that GitHub locked the release's files. It is a check of its own: when it
   fails, the release is complete and only that is wrong.

A pull request publishes nothing. No job but `build` runs the repo's code, and only the others have a
secret or may write.

### Turning a destination on

1. `make update ARGS="-d publish_github_ansible=true"` (or any combination of the answers above), in a PR.
2. On that branch, before the merge: `make repo-apply`. It creates the `release` environment,
   deployable from main only, and for GitHub turns on the repo's immutable releases. That setting
   is for every release of the repo from then on; `make repo-check` reports it when it is off. Where an
   organisation applies settings with a tool of its own, check that it knows `immutable_releases`.
3. For Galaxy: put the API token of the namespace's owner in 1Password, then set it as the `release`
   environment's secret `GALAXY_API_KEY`. A GitHub owner's name gives no right to a Galaxy namespace.
4. Only if a ruleset restricts who creates the release tag: let a GitHub App that is installed on the
   repo with `contents: write` bypass that rule, and give the `release` environment the App's id as the
   variable `RELEASE_APP_ID` and its private key as the secret `RELEASE_APP_PRIVATE_KEY`. Without them the
   workflow's own token creates the tag.

If the current version has no tag yet, that merge releases it. If it has one, the first release to reach
the new destination is the next version. The build checks only public destinations for missing versions.

### Publishing to OpenArtifact

**P1 · Prepare.** Use a private Galaxy v3 group with a hosted deploy target, immutable releases
and first-party names reserved. Check the group routes uploads to the intended repository and
returns same-origin absolute links. Rehearse uploads of the original archives first. If a server
rejects members such as symbolic links, stop. Never repack a signed-off release.

**P2 · Authorise.** In the main-only `release` environment configure `OPENARTIFACT_ANSIBLE_URL`
as `https://HOST/repos/GROUP/api/` and `OPENARTIFACT_ANSIBLE_RELEASE_REPO` as the hosted
repository name for import polling. Configure `OPENARTIFACT_PUBLISH_POLICY` and
`OPENARTIFACT_PUBLISH_AUDIENCE` to match the approved GitHub OIDC trust policy. Bind it to
this repository, workflow, push to main and environment. Issue short-lived deploy tokens
covering only group reads and the required hosted reads and writes. If ingress requires
service authentication, supply the dedicated pair of secrets `OA_ACCESS_ID` and
`OA_ACCESS_SECRET` in that environment. Use a separate identity for installing collections.

**P3 · Enable and verify.** Review `make update ARGS="-d publish_openartifact_ansible=true"`
and its rendered workflow before merging. The new job reuses the build's checked tarball,
authenticates without a checkout, uploads through the group and polls the hosted import.
It checks the group version and a fresh download against the build digest. Redirects, a
different digest and an unexpected task path fail. Re-run failed jobs on the same commit.
To stop future uploads take the same update with `false`, then retire the publisher's trust
policy and ingress access separately. Published files stay in place.

### From GALAXY_PUBLISH

The Actions variable `GALAXY_PUBLISH` did what both answers do now, and is no longer read. A repo that
still sets it to `true` gets a failing check, `GALAXY_PUBLISH is retired`, on its update PR, because
that update alone would stop its releases. To go on as before:
`make update ARGS="-d publish_galaxy_ansible=true -d publish_github_ansible=true"`, then delete the
variable once that is merged (`gh variable delete GALAXY_PUBLISH`). The `release` environment and its
secrets stay as they are, and nothing already released is published again.

### When a release fails

The Galaxy job has three minutes, including one upload of up to 45 seconds and up to 60 seconds
of import polling. If it times out, wait for Galaxy to recover, then **Re-run failed jobs** on
the same commit. The job checks the published digest first in case the upload already succeeded.
GitHub and OpenArtifact can finish independently.

The same commit always builds the same bytes, and nothing published is ever replaced, so running again is
safe. **Re-run failed jobs** runs only what is missing; **Re-run all jobs** also compares what is there.
GitHub offers both for 30 days after the first run. After that, release the next version.

| What happened | What to do |
| --- | --- |
| A job failed (a key, a network error, a destination that was down) | mend the cause, then **Re-run failed jobs** |
| The build's files are gone (the repo keeps artifacts for less than 30 days) | **Re-run all jobs** on that same run |
| "the draft of ... holds other files" | delete that draft, which nobody could see, and re-run |
| Galaxy refused or could not import the tarball | mend the key or the namespace and re-run; for the collection's own fault, release the next version |
| "is published with other files", "Galaxy serves a different digest" | release the next version |
| A later merge warns that the version is missing somewhere | re-run the run of the commit its tag is at, or release the next version |
| `immutable-release` failed | nothing for this version; `make repo-apply` covers the next |

### Using a release from GitHub

`SHA256SUMS` is one line, `<sha256>  <namespace>-<name>-<version>.tar.gz` (`sha256` is the same file under
its old name). From an empty directory:

```sh
gh release download v1.2.3 --repo <owner>/<repo> --pattern '*.tar.gz' --pattern SHA256SUMS
sha256sum --check --strict SHA256SUMS
ansible-galaxy collection install ./<namespace>-<name>-1.2.3.tar.gz -p ./collections --offline --no-deps
```

- `--offline --no-deps` installs this file alone and never asks Galaxy. Install what its `galaxy.yml`
  depends on first, the same way or from a mirror.
- The checksum file sits beside the tarball, so alone it only proves the download. To pin a release, keep the
  version **and** the sha256 in your own repo, taken when you reviewed it, and compare with that. GitHub's
  own word on both is in `gh api repos/<owner>/<repo>/releases/tags/v1.2.3`: `immutable`, and each asset's
  `digest`.
- Renovate can propose the next version (datasource `github-releases`). A proposal is not an approval: the
  new sha256 is reviewed like any change, and merging it installs nothing by itself.

## Who may create a release tag, and other rules of your own

- **Only the release App may create release tags:** `make update ARGS="-d release_app_id=<id>"`
  with the App's id writes `.github/rulesets/release-tag-creation.json`. The App belongs to the repo's owner:
  an organisation's repo needs the organisation's App, here and as `RELEASE_APP_ID` above. Beside a
  python library the rule covers the collection's `ansible-v*` tags alone: `release.yml` creates the library's.
- **The repo's admins may bypass the rulesets:** `-d admin_bypass=true` adds the admin role to the
  `bypass_actors` of each. Off, as in a new repo, nobody may.
- `make repo-apply` stops, with nothing changed, when GitHub has a ruleset that no file in `.github/rulesets/`
  declares. Declare it in a file there, `bypass_actors` included, or delete it by name:
  `make repo-apply ARGS="--delete-ruleset main-protection"` prints its JSON first, to put it back from. One
  whose name is declared is overwritten with the file: `make repo-check` shows the difference first.
- **A repo whose old rules require checks that are going away:** merge the stack beside the old workflows
  first. Then, on main, `make repo-apply` with `--delete-ruleset` for each old ruleset that the template's
  replace (`main`, `ci-ansible`, `version-tags`). Then remove the old workflows in a second PR. At no point is
  main without its required checks, and no PR waits for one that never reports.

## A collection with galaxy.yml at the repo's root

A collection that predates this stack keeps `galaxy.yml`, `roles/` and `plugins/` at the root. It
takes the stack as it is and says where the collection is, in `project.mk`:

```make
ANSIBLE_COLLECTION := .
```

Then delete the example collection (`ansible/galaxy.yml`, `meta/`, `roles/`, `plugins/`, `tests/`,
`README.md`, `CHANGELOG.md`, `.ansible-lint`: seeds, never written again). Give each of the
collection's top-level directories (`meta/`, `plugins/`, `roles/`, `tests/`) a `PURPOSE.md`, which
`make lint` asks of every one (`docs/PURPOSE.md` shows the form), keep those out of the tarball with
`"*/PURPOSE.md"` in `build_ignore`, and run `make docs-index`. The template's own files at the root
(`ansible/`, `make/`, `tools/`, `docs/template/`, `.github/`, `.devcontainer/`, `Makefile`, `project.mk`, ...)
are never checked or built as the collection's: `.ansible-lint` and `build_ignore` need not name
them.

### A helper in tools/

`tools/` is the template's directory, so nothing in it is built, a file of your own included. If a playbook
or a role needs one at runtime, name it in `project.mk`:

```make
ANSIBLE_INCLUDE := tools/namespace.py tools/callbacks/progress.py
```

Each is then linted, tested and built like the rest of the collection. Name files that git tracks, one by
one: a directory, a pattern, a link, or a file of the template's fails every check. A file that only
development needs stays out. In `ansible/` there is nothing to name: everything tracked there is built.

### From a builder of your own

1. Name in `ANSIBLE_INCLUDE` what your builder ships from `tools/`, and in `build_ignore` what it leaves out.
2. Build both, and compare the lists of files (`tar -tzf <tarball> | sort`) until every difference is one you
   want. The checksums differ even then: never replace the file of a version that is already released.
3. Turn on where releases go ("Turning a destination on"), then remove the builder and its workflow. Its
   checks of what an installed collection does are still worth keeping, as tests over `make ansible-build`'s
   tarball.
4. If the current version is released, it must have its tag (`v<version>`) before that merge: then nothing is
   published, and the next version is the first that the template builds. Without the tag, the merge
   releases the current version again, as other bytes.

## Rules for agents

- Change the version only to release, and always with its `CHANGELOG.md` section.
- Roles declare their arguments in `meta/argument_specs.yml`; modules and plugins carry their
  documentation, which `make ansible-sanity` checks.
- A sanity failure is fixed, or ignored in `tests/sanity/ignore-<ansible-core version>.txt` with
  the reason as a comment.
- Dependencies on other collections are ranges in `galaxy.yml` (`">=1.0.0,<2.0.0"`), never a
  `requirements.yml` only CI reads. Renovate widens a range when a release falls outside it, in a PR
  that never merges itself. Rules of your own go in `renovate.json` (docs/template/core.md).
- A gate's finding is fixed in the role. A `devkit.toml` holds facts about the collection, not
  switches; `.disclose-allow` is for a fixture that cannot be written with a reserved example.

## Files without an ownership header

Every other file of this stack says in its first lines whose it is ([core.md](core.md) has the words).
These can't say it themselves:

| Files | Owner | Why there is no header |
| --- | --- | --- |
| `ansible/.python-version` | owned | one version, read by several tools |
