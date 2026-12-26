**devkit-core v0.10.1** (aab33ed): dk v0.9.0's api-check scope (`[tool.devkit]` api scope and
declared breaks, #119), v0.9.1's fragment commands, which run without a
`.copier-answers.yml`, and v0.10.0's made-up settings and log for `make smoke`
(https://github.com/Richard-Lynch/template-core/issues/268). `make friction` now files in the
template-core that the repo was rendered from (`_src_path` in `.copier-answers.yml`), whoever owns
it. A repo rendered from a directory, or from a template under another name, is refused with
`_src_path is not template-core on GitHub`: file the issue by hand in the template's repo. A repo
rendered from `gh:Richard-Lynch/template-core` sees no change. The dev image rebuilds onto it on
the next `make`. v0.10.1 changes only how template-core itself
is released.
