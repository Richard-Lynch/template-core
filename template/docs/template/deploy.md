# The deploy stack (template-core)

<!-- managed by template-core: updated with the template; put your own notes elsewhere in docs/. -->

How the deploy stack (`deploy/`: an Ansible repo that deploys) checks a pull request and deploys a merge.

## How a deploy runs

A **unit** is what deploys on its own: a playbook, its variables and its proof, in `deploy/deploy.toml`.
A merge to `main` deploys every unit it affects (`.github/workflows/cd.yml`), one after the other, every
`dev` unit before any `prod` one. For each unit:

| Step | What runs |
| --- | --- |
| preview | the play in check mode with a diff; for a unit with `apply_vars`, the play without them |
| apply | the play, with its `apply_vars` |
| second run | the same again; it must report `changed=0` |
| proof | the `prove` play, if the unit has one |

The first failure ends the run, so a failed dev unit keeps every prod unit as it is. A host that can't be
reached and a play that ran nowhere are failures too. A failed run opens an issue, or comments on
the open one, with the unit, the step, the run and how to roll back.

A run deploys what every commit since the last successful run touched. So the units of a failed run, and
of a waiting run that a newer merge replaced, are deployed by the next one.

`make deploy-plan` lists what your branch affects; the pull request's `deploy` run shows the same on its
page. `make deploy UNIT=hello-dev` previews a unit from your machine, and `APPLY=1` deploys it with the
code CD runs. `make play PLAYBOOK=deploy/playbooks/<play>.yml [EXTRA='name=value'] [CHECK=1]` runs one play.
All of these log to `logs/ansible-runs/`. Nothing stops a deploy by hand while CD deploys: look first.

`make play` and `make deploy` run on the host and need uv, and `deploy/.headless.env` (gitignored; in this
checkout or the main one), a shell file that sets:

- `ANSIBLE_PRIVATE_KEY_FILE`: the path of the SSH key;
- `OP_SERVICE_ACCOUNT_TOKEN`: a 1Password service account's token. Plays that read 1Password need the
  `op` program as well.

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

- Paths are relative to `deploy/`. In `paths` a `*` matches `/` too. The playbook, `vars_file` and `prove`
  count without being listed.
- A change to `inventory/`, `ansible.cfg`, `requirements.yml` or a package that ansible-core runs with (in
  `uv.lock`) affects every unit: all of them are made from it. The tools' own files, `known_hosts` and
  `tests/` affect none.
- `make deploy-units` fails on a file that is not there, a pattern that matches nothing, and a file that no
  unit uses. A play run by hand goes in `manual`.
- A new host needs its key in `deploy/known_hosts`. Host keys are always checked.
- A diff ends up in the log: a task that handles a secret needs `no_log: true`.
- To retire a unit, merge a play that removes the thing first, and the unit's deletion after it.

## Turning CD on

Off is the default: every job of `cd.yml` is skipped. To turn it on:

1. `make repo-apply` creates the `deploy` environment, which gives its secrets to `main` only, and
   requires the deploy check.
2. Put the secrets in **that environment**, not in the repository: `DEPLOY_SSH_KEY` (the private key) and
   `OP_SERVICE_ACCOUNT_TOKEN`.
3. Register the runner with the label of the copier answer `deploy_runner`, and guard it (below). It
   needs git, make, bash, an SSH client, a way to the hosts, and `op` if a play reads 1Password.
4. Set the Actions variable `DEPLOY_FROM` to the full id of the commit that is live. The next merge
   deploys what every commit after it touched. Later runs start from the last success; set it again
   only to skip ahead to a commit you deployed by hand.

Delete the variable to turn CD off.

### Guarding the runner

The repository makes sure of this: only `cd.yml` names the runner, it starts on a push to `main` alone, the
secrets are the environment's, and `runner-guards.yml` fails a pull request that gives another job the
runner. It can't stop a pull request's own workflow file from **asking** for the runner: GitHub runs that file
as the pull request has it, before any check has judged it. It would get no secret, but it would be code on a
machine that reaches the hosts. So the runner's side has to refuse it, twice:

- **The runner group** (an organisation's setting): only this repository, and only the workflow
  `<owner>/<repo>/.github/workflows/cd.yml@refs/heads/main`. A personal account has no runner groups: there the
  hook is the only refusal.
- **A job-started hook** on the runner: `ACTIONS_RUNNER_HOOK_JOB_STARTED=/opt/runner/only-cd.sh` in the
  runner's `.env`, owned by root and not writable by the runner's user. A failing hook ends the job
  before its first step:

  ```sh
  #!/bin/sh
  [ "$GITHUB_EVENT_NAME" = push ] && [ "$GITHUB_REF" = refs/heads/main ] &&
    [ "$GITHUB_WORKFLOW_REF" = "<owner>/<repo>/.github/workflows/cd.yml@refs/heads/main" ] && exit 0
  echo "this runner takes only cd.yml on main" >&2
  exit 1
  ```

Use a runner for this repository alone, a fresh one for each job if you can.

## The first run

Before you set `DEPLOY_FROM`, run `make deploy UNIT=<unit>` for each unit from `main` and read the preview: it
should show no change, or only one you want. Then set the variable and merge something small that
affects a dev unit.

## Rolling back

Revert the merge. The revert is a change to the same files, so its merge deploys the same units as they were,
even after a deploy that failed halfway. What a revert doesn't undo (a migrated database) is the
unit's `rollback` text, which the issue repeats.

**Re-run failed jobs** is safe on the newest run. On an older one it is refused, since it would deploy an old
commit over a newer one. If the plan itself is wrong, fix it on `main`: the next run takes both.

## Keeping a pull request fast

Every check of a pull request should finish in under 5 minutes.

- The jobs run side by side, so the slowest one counts. Most of a small repo's time is the devcontainer
  starting, about a minute on GitHub.
- `make deploy-lint` lints only what the branch changes and the plays of the units it affects; everything
  when what they share changes, and on `main`. ansible-lint does the syntax check, so there is no second one.
- `deploy/tests` is what grows: one real `ansible-playbook` run takes about a second. A config repo whose
  tests took 4 of its 5 minutes had 280 of them, run one by one. Test a play's logic, not each of its values.

Times: TBD
