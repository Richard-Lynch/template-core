# Changelog

The template's releases: `v*` tags on main. Generated repos move to one with
`make update VERSION=vX.Y.Z`. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions: [SemVer](https://semver.org). Releases before v1.2.3 are described by their tags' commits.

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
