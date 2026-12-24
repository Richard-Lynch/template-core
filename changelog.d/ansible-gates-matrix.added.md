**The ansible stack runs ansible-devkit's gates itself, on a declared list of ansible-core versions**
(D188, D189). `make ansible-check` gains `make ansible-gates` (ansible-devkit's static checks of
roles, plugins and molecule scenarios; a `devkit.toml` beside `galaxy.yml` is read if there is one), and
`make check-core` gains `make ansible-disclose` (its disclosure gate over what a branch adds to
`main`; exemptions in `.disclose-allow`). ansible-devkit is a locked tool in `ansible/uv.lock`: run
`make setup` and commit the lock. Sanity and the unit tests run on each of
`ANSIBLE_CORE_VERSIONS` (one, `2.21`; add a second in `project.mk` while moving to it). Renovate
widens `galaxy.yml` dependency ranges. Beside a collection at the repo's root, none of the
template's files are checked or built as the collection's.
