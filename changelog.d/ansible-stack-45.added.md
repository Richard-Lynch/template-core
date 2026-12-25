**An ansible stack: an Ansible collection, checked and released to Galaxy** (D185,
https://github.com/Richard-Lynch/template-core/issues/45): `stacks` takes `ansible`, which puts a
collection in `ansible/` (`galaxy.yml`, an example role, filter and unit test: all seeded) and asks
its Galaxy namespace and name. `make ansible-check` (ansible-lint, `ansible-test sanity` and
`units`, the Galaxy build) is its one required check. `ansible-release.yml` publishes
`galaxy.yml`'s version when it has no release yet, then tags and releases; an unchanged version
releases nothing. Publishing is off until the repo sets the variable `GALAXY_PUBLISH` and the
`release` environment's secret `GALAXY_API_KEY` (`docs/template/ansible.md`). Add it to a repo with
`make add-stack STACK=ansible`; nothing changes in a repo without it.
