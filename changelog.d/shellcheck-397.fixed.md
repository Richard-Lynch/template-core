The devcontainer has `shellcheck`, which two gates were skipping without failing
(https://github.com/Richard-Lynch/template-core/issues/397). `make ansible-sanity` now checks a
collection's `*.sh` files, and fails when ansible-test skips a test because its program is not
installed. In every repo, actionlint (`make lint`) now checks the `run:` scripts of your workflows
too, so a script of your own may get a finding: fix the script.
