Beside a collection at the repo's root, `make ansible-sanity` no longer fails on a
`tests/sanity/ignore-*.txt` line that names a template file (ansible-devkit's own sanity run needs
such lines while its workflow is still called; the stack leaves those files out and now drops the
lines from its copy too). A malformed `deps-baseline.json` is reported in one line.
