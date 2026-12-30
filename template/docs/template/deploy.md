# The deploy stack (template-core)

<!-- managed by template-core: updated with the template; put your own notes elsewhere in docs/. -->

How the deploy stack (`deploy/`: an Ansible repo that deploys) checks a pull request and deploys a merge.

## Choosing the collection server

Run `make deploy-lint` with the selected environment. The same selection applies to `make play`
and `make deploy` on the host. Keep each collection’s `name` and `version` in
`deploy/requirements.yml`. A per-entry source, URL or file is refused when a server is selected.
Set the variables in the calling environment, outside the deployment credentials file.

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

## How a deploy runs

A **unit** is what deploys on its own: a playbook, its variables and its proof, in `deploy/deploy.toml`.
A merge to `main` deploys every unit it affects (`.github/workflows/cd.yml`), one after the other, every
`dev` unit before any `prod` one. For each unit:

| Step | What runs |
| --- | --- |
| preview | the play in check mode, with a diff if you run it by hand; for a unit with `apply_vars`, the play without them |
| apply | the play, with its `apply_vars` |
| second run | the same again; it must report `changed=0` |
| proof | the `prove` play, if the unit has one |

The first failure ends the run, so a failed dev unit keeps every prod unit as it is. A host that can't be
reached and a play that ran nowhere are failures too. A failed run opens an issue, or comments on
the open one, with the unit, the step, the run and how to roll back.

A run deploys what every commit since the last good run touched. So the units of a failed run, and of a
waiting run that a newer merge replaced or overtook, are deployed by the next one. (A merge that
starts no run, because of `[skip ci]` or because a workflow's own token made it, is deployed by the next.)

Only what a pull request merged is deployed: the plan asks GitHub about each of those commits, and the
deploy job about its own before it reads a secret. That job also stops unless the rules on `main` want an
approval that a new push dismisses and that whoever pushed last can't give. A commit that got onto `main` another way stops
CD. Look at it, then set `DEPLOY_FROM` to it, once it is deployed by hand or needs no deploy.

`make deploy-plan` lists what your branch affects; the pull request's `deploy` run shows the same on its
page. `make deploy UNIT=hello-dev` previews a unit from your machine, and `APPLY=1` deploys it with the
code CD runs. `make play PLAYBOOK=deploy/playbooks/<play>.yml [EXTRA='name=value'] [CHECK=1]` runs one play.
All of these log to `logs/ansible-runs/`. Nothing stops a deploy by hand while CD deploys: look first.

`make play` and `make deploy` run on the host and need uv, and `~/.config/<project>/deploy.env` (`chmod
600`), a shell file that sets:

- `ANSIBLE_PRIVATE_KEY_FILE`: the path of the SSH key, a private key without a passphrase: ssh agents
  (1Password's too) are not asked. An `IdentityFile` that your `~/.ssh/config` has for the host is still offered;
- `OP_SERVICE_ACCOUNT_TOKEN`: a 1Password service account's token. Plays that read 1Password need the
  `op` program as well.

### What the devcontainer can reach

Whatever runs in the devcontainer, an agent too, can write to the checkout. So the credentials and the SSH
key are refused inside it, and the programs that get them (the venv, uv's cache, the collections) are kept
in `~/.cache/<project>/`. The playbooks, the scripts and the Makefile of the checkout stay editable from
there, so read `git diff` before a deploy by hand; CD runs what was merged. A file in `deploy/` that git does not
track and Python or ansible would load (`.py`, `.pyc`, `.so`) is refused.

**Code in the devcontainer can still reach this machine's deploy credentials.** Every devcontainer has the
host's Docker socket, those of repos that only deploy too, and with it a container can mount any
file of yours. That is a decision, not an oversight. The above stops mistakes, not code that means harm: for
that, keep the credentials off the machine and deploy through CD alone.

Claude Code asks before `make play`, `deploy`, `repo-apply` and `bootstrap` and before a `uv run` that names
`deploy/`, and may not read
`~/.config/<project>/`. Those rules read a command's text: they catch a mistake, and are no security
boundary (`bash -c "make deploy"` gets by; [core.md](core.md) has the list).

## Adding a unit

```toml
[units.web-dev]
stage = "dev"                         # dev or prod
playbook = "playbooks/web.yml"
vars_file = "apps/web-dev.yml"        # optional
apply_vars = { web_apply = true }     # optional: the play only looks without them, and applies with them
prove = "playbooks/web_prove.yml"     # optional; it gets the vars_file too
paths = ["roles/web/*"]               # optional: what else the unit is made from
rollback = "Restore the database."    # optional: what a revert alone does not undo
```

- **All that a play reads must be in `deploy/`.** A change to a file elsewhere in the repo deploys nothing,
  and nothing says so.
- Paths are relative to `deploy/`. In `paths` a `*` matches `/` too. The playbook, `vars_file` and `prove`
  count without being listed.
- A change to `inventory/`, `ansible.cfg`, `requirements.yml` or a package that ansible-core runs with (in
  `uv.lock`) affects every unit: all of them are made from it. The tools' own files, `known_hosts` and
  `tests/` affect none.
- `make deploy-units` fails on a file that is not there, a pattern that matches nothing, and a file that no
  unit uses. A play run by hand goes in `manual`.
- A new host needs its key in `deploy/known_hosts`. Host keys are always checked.
- **A task that handles a secret needs `no_log: true`**: everyone can read the log of a public repo. As a
  second net, GitHub Actions gets no `--diff` output (the preview still names each task that would change; a
  task's own `diff: true` does print), and whatever `op` answered during the deploy is printed as `***`. That
  covers the lines of a value of 4 characters or more, as they are and quoted (as JSON, YAML or Python, twice
  too). It does not cover a value with control characters, or what a play makes from one, such as its base64.
  By hand nothing is masked.
- **`DEPLOY_TMP`** is a directory for a play's temporary files on the machine it runs from, such as a cache of
  credentials: `lookup('env', 'DEPLOY_TMP')`. Each `make play` and `make deploy` gets a new one, outside
  the checkout and readable by you alone, for all its steps. It is removed at the end, also after a failure
  or a signal (not after `kill -9`; in CD the job's last step removes it then). `OP_CREDENTIALS_CACHE_FILE`
  names a file in it, where the lookup `richard_lynch.common.onepassword_cached` keeps what it read; a release
  that does not know that variable writes `.credentials_cache.json` next to `ansible.cfg`.
- To retire a unit, merge a play that removes the thing first, and the unit's deletion after it.

## Turning CD on

Off is the default: every job of `cd.yml` is skipped. **Leave it off unless your plan is GitHub Enterprise
Cloud** ("Guarding the runner", below, says why) **or a service of yours deploys** ("A deploy service"). Turn it on in this order; the secrets come after the
proof that nobody else gets the runner.

1. **Settings.** `make repo-apply` creates the `deploy` environment, which gives its secrets to `main` only,
   and requires the deploy check and the runner guards.
2. **The runner**, guarded as below, with the label of the copier answer `deploy_runner`. It needs git,
   make, bash, an SSH client, a way to the hosts, and `op` if a play reads 1Password.
3. **Prove the refusals**, below.
4. **An approval on `main`**, below, and the proof that the rule is live:

   ```sh
   gh api repos/<owner>/<repo>/rules/branches/main --jq 'any(.[]; .type == "pull_request"
     and .parameters.required_approving_review_count >= 1 and .parameters.dismiss_stale_reviews_on_push
     and .parameters.require_last_push_approval)'
   ```

   It must answer `true`. `false`, an error and no answer all mean: no secrets yet. Every deploy asks
   again before it reads a secret, and stops unless the answer is `true`.
5. **The secrets**, in that environment and not in the repository: `DEPLOY_SSH_KEY` (the private key) and
   `OP_SERVICE_ACCOUNT_TOKEN`.
6. **The Actions variable `DEPLOY_FROM`**: the full id of the commit that is live. The next merge
   deploys what every commit after it touched. Later runs start from the last good one; set it again
   only to skip ahead to a commit you deployed by hand, or after a forced push to `main`.

Delete the variable to turn CD off.

### Guarding the runner

The repository makes sure of this: only `cd.yml` names the runner, it starts on a push to `main` alone, the
secrets are the environment's, `make deploy-units` fails when any other job asks for something else than a
literal GitHub-hosted label (`ubuntu-latest`; no expression, group or `self-hosted`) or `cd.yml` has another
trigger, and the required check `runner guards` fails a pull request that gives another job the
runner. (A pull request that edits `runner-guards.yml` as well can keep that check green, so it catches a
mistake and is no boundary.) It can't stop a branch's own workflow file from **asking** for the runner:
GitHub runs that file before any check has judged it. It would get no secret, but it would be code on a
machine that reaches the hosts. So the runner's side has to refuse it, twice, and only GitHub Enterprise Cloud
has both:

- **The runner group** (an organisation's setting): only this repository, and only the workflow
  `<owner>/<repo>/.github/workflows/cd.yml@refs/heads/main`. GitHub documents the limit to a workflow
  [for Enterprise Cloud alone](https://docs.github.com/en/enterprise-cloud@latest/actions/how-tos/manage-runners/self-hosted-runners/manage-access#changing-which-workflows-can-access-a-runner-group).
  On the Team plan a group can be limited to repositories, not to a workflow, and a personal account has no
  groups.
- **The job-started hook**, `deploy/runner/only-cd.sh`. Copy it to the runner, outside any checkout, owned by
  root and not writable by the runner's user, and set `ACTIONS_RUNNER_HOOK_JOB_STARTED=/opt/runner/only-cd.sh` in the
  runner's `.env`, which that user must not be able to write either. It kills the runner's worker: a hook
  that only fails leaves every step with `if: always()` to run.

**On the Team plan and on a personal account, don't turn CD on.** Any branch pushed to this repository can ask
for the runner there, and the hook alone stands between it and the machine. That is not enough for
credentials that reach every host. `make deploy` from your machine works without a runner.

Give each job a fresh runner (`--ephemeral`, in a new machine or container), for this repository alone.
What one job leaves on a runner, the next one runs. A runner that dies in the middle of a job keeps the key
file until its disk is gone or the next job starts.

### A deploy service

With the copier answer `deploy_service: true`, `cd.yml` deploys nothing itself. Its job `apply` runs
`deploy-client <repo>` on the runner, without a checkout, a token's permission or a secret. The client
asks a service of yours to deploy `main`, and waits. So the runner needs no credential and no way to the hosts:
a branch's code that gets it can only ask for a deploy of `main`. That makes CD usable without the runner
group's limit to a workflow; still give each job a fresh runner. template-core has neither the client nor the service. They have to do this:

- **The client** exits with 0 when all of `main` is deployed. For a unit that failed it writes `unit=<name>` and
  `step=<step>` to `$GITHUB_OUTPUT`; `report` puts them in the issue, unless they don't look like such names.
- **The service** has the credentials. It takes the commit from GitHub and never from the client, checks what
  "Who can deploy", below, asks for, and keeps its own record of what is live. Stopping the job, or its limit
  of 5 hours, does not stop the service.

`DEPLOY_FROM` only turns this on: any value does. The secrets and the `deploy` environment above are not used.

### Proving the refusals

Before there is any secret, from a throwaway branch. Each refused job gets a step
`{ if: always(), run: touch /tmp/not-refused }`: a red job proves nothing, that file's absence on the runner
does. Do it with the hook alone (the group's workflow rule off for the moment), then with both.

1. A pull request with a new workflow, on `pull_request`, that asks for the runner.
2. A push to a branch with an edited `cd.yml` that starts on that branch.
3. **Re-run all jobs** on an old `cd` run once `main` has moved on. This job is `cd.yml` on `main`, so the
   runner takes it, and `make deploy-verify` has to refuse it, or `plan` before it. Do this one with
   `DEPLOY_FROM` set for the moment, still without secrets.
4. Another repository of the same owner, with a copy of `cd.yml`.

template-core tests the hook with a stand-in for the worker, and read in the runner's source (v2.339.1) that
the worker is the hook's parent. It has **not** run it on a registered runner: these four are that test.

### Who can deploy

Whoever can merge. As generated, the `main` ruleset wants a pull request and green checks but **no
approval**. So a token that can write the repository's contents is enough: it can push to any pull request
that is open (one of Renovate's, say), wait for the checks and merge it. That is a merged pull request, and
CD deploys it. So this stack needs a rule on `main` that wants an approval by another identity and drops it
on every push: your organisation's ruleset, or a file of your own in `.github/rulesets/` with
`"required_approving_review_count": 1`, `"dismiss_stale_reviews_on_push": true` and
`"require_last_push_approval": true`, which `make repo-apply` applies. Whoever can bypass that rule can
deploy alone, so keep its `bypass_actors` empty. Nothing here stops someone who holds both identities, or an
administrator who changes the rules. The check that a pull request was merged is in the code it checks: it
stops a stray commit on `main`, not someone who may push there.

## The first run

Before you set `DEPLOY_FROM`, run `make deploy UNIT=<unit>` for each unit from `main` and read the preview: it
should show no change, or only one you want. Then set the variable and merge something small that
affects a dev unit.

## Rolling back

Revert the merge. The revert is a change to the same files, so its merge deploys the same units as they were,
even after a deploy that failed halfway. What a revert doesn't undo (a migrated database) is the
unit's `rollback` text, which the issue repeats.

A play that fails still runs the handlers it notified (`force_handlers`), since the next deploy finds
nothing changed and would not. A host that could not be reached halfway has missed them: restart there
by hand what the play had configured.

**Re-run failed jobs** is safe on the newest run. On an older one it is refused, since it would deploy an old
commit over a newer one. If the runner is offline, the job waits for up to a day and no issue is opened
until then: look at the `cd` runs after a merge. If the plan itself is wrong, fix it on `main`: the next run takes both.

## Rules for agents

- Run a play only through `make play` or `make deploy`, never `ansible-playbook`. Both reach real hosts, so ask
  first.
- All that a play reads is in `deploy/`.
- A failed deploy is fixed forward, or by reverting its merge.

## Keeping a pull request fast

Every check of a pull request should finish in under 5 minutes.

- The jobs run side by side, so the slowest one counts. Most of a small repo's time is the devcontainer
  starting, about a minute on GitHub.
- `make deploy-lint` lints only what the branch changes and the plays of the units it affects; everything
  when what they share changes, and on `main`. ansible-lint does the syntax check, so there is no second one.
- `deploy/tests` is what grows: one real `ansible-playbook` run takes about a second. A config repo whose
  tests took 4 of its 5 minutes had 280 of them, run one by one. Test a play's logic, not each of its values.

`make deploy-check` as generated takes 7 s on a laptop, once the devcontainer is up. Two units deploy to
one local host, all their steps, in about 6 s.
